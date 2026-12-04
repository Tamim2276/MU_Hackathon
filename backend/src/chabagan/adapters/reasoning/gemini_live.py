"""Gemini 3.8 Live adapter (plan 4.21): AUDIO out, read the output transcription as the answer.

The team's tested method, followed exactly:
- `response_modalities=["TEXT"]` fails (1007), so we ask for AUDIO with `output_audio_transcription` and
  ignore the audio bytes; transcript chunks are concatenated.
- A reply ends at `generation_complete`; `turn_complete` ends it only if this reply already produced text
  (a late `turn_complete` from the previous turn must not end or empty the next reply); `interrupted` is
  ignored.
- The adapter owns one background thread with its own event loop; callers stay synchronous and use
  `ask(prompt)`. Each call has a timeout; a connection failure is retried once on a fresh session.
- Session mode here is `per_call` (one Live session per question). `per_agent_run` arrives with the agent
  (R7), which is the only caller that asks several questions in one run.

`GeminiReasoning` turns the four AI calls into spoken-line prompts and parses the transcript with the
speech parser; anything unparseable is returned as `ok=False`, so the guardrail moves to the next adapter.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from chabagan.adapters.reasoning import speech_parser as sp
from chabagan.adapters.reasoning.rules import FLAGS, RulesReasoning
from chabagan.application.agent import prompts
from chabagan.application.ports.reasoning import (
    IntentRequest,
    LogClassificationRequest,
    NarrativeRequest,
    OwnerRequest,
    ReasoningResult,
)

NAME = "gemini_live"
_EMPTY_ROUNDS = 20  # receive() streams that ended with no text before we give up on this reply


async def read_reply(receive: Callable[[], AsyncIterator[Any]]) -> str:
    """Read one reply from a Live session; see the module docstring for the end-of-reply rules."""
    parts: list[str] = []
    for _ in range(_EMPTY_ROUNDS):
        async for message in receive():
            content = getattr(message, "server_content", None)
            if content is None or getattr(content, "interrupted", False):
                continue
            chunk = getattr(getattr(content, "output_transcription", None), "text", None)
            if chunk:
                parts.append(chunk)
            done = getattr(content, "generation_complete", False) or getattr(content, "turn_complete", False)
            if done and parts:
                return "".join(parts).strip()
        await asyncio.sleep(0)  # receive() stops at turn_complete; a stale one came first: read again
    raise TimeoutError("the Live session ended every stream without a transcript")


class GeminiLiveClient:
    """Synchronous `ask(prompt) -> transcript` over the Live API, on its own event-loop thread."""

    def __init__(
        self,
        api_key: str,
        model: str,
        api_version: str = "v1beta",
        timeout_seconds: float = 25.0,
        connect: Callable[[], Any] | None = None,  # tests: returns an async context manager -> session
    ) -> None:
        self.model = model
        self._key, self._version, self._timeout = api_key, api_version, float(timeout_seconds)
        self._connect = connect
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self._client: Any = None

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None:
                loop = asyncio.new_event_loop()
                threading.Thread(target=loop.run_forever, name="gemini-live", daemon=True).start()
                self._loop = loop
            return self._loop

    def ask(self, prompt: str) -> str:
        future = asyncio.run_coroutine_threadsafe(self._ask(prompt), self._ensure_loop())
        return future.result(timeout=self._timeout * 2 + 5)

    async def _ask(self, prompt: str) -> str:
        try:
            return await asyncio.wait_for(self._once(prompt), self._timeout)
        except TimeoutError:
            raise
        except Exception:  # the session closed (time limit, network, 429/503): one fresh session
            return await asyncio.wait_for(self._once(prompt), self._timeout)

    def _session(self) -> Any:
        if self._connect is not None:
            return self._connect()
        from google import genai
        from google.genai import types

        if self._client is None:
            self._client = genai.Client(
                api_key=self._key, http_options=types.HttpOptions(api_version=self._version)
            )
        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"], output_audio_transcription=types.AudioTranscriptionConfig()
        )
        return self._client.aio.live.connect(model=self.model, config=config)

    async def _once(self, prompt: str) -> str:
        async with self._session() as session:
            await session.send_client_content(turns=_user_turn(prompt), turn_complete=True)
            return await read_reply(session.receive)


def _user_turn(prompt: str) -> Any:
    try:
        from google.genai import types
    except ImportError:  # pragma: no cover - the SDK is pinned in the lock file
        return {"role": "user", "parts": [{"text": prompt}]}
    return types.Content(role="user", parts=[types.Part(text=prompt)])


class GeminiReasoning:
    """The Reasoning port over Gemini Live, spoken-line protocol + speech parser."""

    name = NAME

    def __init__(self, ask: Callable[[str], str], model: str) -> None:
        self._ask, self.model = ask, model
        self._rules = RulesReasoning()

    def _call(self, prompt: str, parse: Callable[[str], dict[str, Any]]) -> ReasoningResult:
        start = time.monotonic()
        transcript = self._ask(prompt)  # transport errors propagate: the guardrail counts them
        ms = int((time.monotonic() - start) * 1000)
        try:
            data = parse(transcript)
        except sp.Unparseable as err:
            return ReasoningResult(NAME, self.model, transcript, "", ok=False, error=f"unparseable: {err}",
                                   duration_ms=ms)  # fmt: skip
        text = json.dumps(data, sort_keys=True)
        return ReasoningResult(NAME, self.model, transcript, text, ok=True, duration_ms=ms)

    def classify_logs(self, req: LogClassificationRequest) -> ReasoningResult:
        p = prompts.classify_logs(req)

        def parse(transcript: str) -> dict[str, Any]:
            spoken = sp.split_lines(transcript)
            lines = []
            for n, line in enumerate(req.lines, start=1):
                if n not in spoken.items:
                    raise sp.Unparseable(f"item {n} has no answer")
                said = sp.closed_word(spoken.items[n], sp.FAILURE_MODES, "failure mode")
                flag = line.response_flags if line.response_flags in FLAGS else None
                lines.append({
                    "ref": p.item_refs[n],
                    "failure_mode": flag or said,  # a structured proxy flag always wins over text
                    "source": "flags" if flag else "text",
                    "disagreement": bool(flag and said not in ("UNKNOWN", flag)),
                })  # fmt: skip
            return {"lines": lines}

        return self._call(p.text, parse)

    def judge_intent(self, req: IntentRequest) -> ReasoningResult:
        if any(re.search(pattern, req.message, re.I) for pattern, _, _ in req.corrections):
            return self._rules.judge_intent(req)  # an operator correction is code, not a model judgement
        p = prompts.judge_intent(req)

        def parse(transcript: str) -> dict[str, Any]:
            spoken = sp.split_lines(transcript)
            intent = sp.closed_word(spoken.fields.get("intent", ""), sp.INTENTS, "intent")
            reason = spoken.fields.get("reason") or ""
            if req.is_emergency and intent != "deliberate":
                reason = f"{reason} (the change matches the emergency record)".strip()
            return {"intent": intent, "reasons": [reason] if reason else [], "influenced_by": []}

        return self._call(p.text, parse)

    def correlate_owner(self, req: OwnerRequest) -> ReasoningResult:
        if not any(s.kind == "CLIENT" and s.status == "error" and s.peer_service for s in req.spans):
            return self._rules.correlate_owner(req)  # nothing failing to correlate: no question to ask
        p = prompts.correlate_owner(req)
        directory = sorted(
            {s.service for s in req.spans} | {s.peer_service for s in req.spans if s.peer_service}
        )

        def parse(transcript: str) -> dict[str, Any]:
            spoken = sp.split_lines(transcript)
            f = spoken.fields
            return {
                "caller": sp.service_name(f.get("caller", ""), directory),
                "callee": sp.service_name(f.get("callee", ""), directory),
                "constrained_at": sp.closed_word(
                    f.get("constrained at", ""), sp.CONSTRAINED_AT, "constrained at"
                ),
                "ruled_out": [],
                "evidence": sp.refs_for(sp.item_numbers(f.get("evidence items", "")), p.item_refs),
            }

        return self._call(p.text, parse)

    def narrate(self, req: NarrativeRequest) -> ReasoningResult:
        p = prompts.narrate(req)

        def parse(transcript: str) -> dict[str, Any]:
            found = re.search(r"narrative\s*:\s*(.+)", transcript, re.I | re.S)
            text = re.sub(r"\s+", " ", found.group(1)).strip() if found else ""
            if len(text) < 12:
                raise sp.Unparseable("no narrative line")
            return {"narrative": text, "unresolved": list(req.facts.get("unresolved", []))}

        return self._call(p.text, parse)
