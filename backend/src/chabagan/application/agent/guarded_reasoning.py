"""GuardedReasoning: the one door to AI for every stage (plan 4.9, 4.16, 4.21).

Chain: Gemini Live -> (Qwen2.5, not built) -> rules. The rules adapter is always the last one.
Input layer: untrusted text is scanned for injection patterns (flagged, never obeyed).
Output layer: the adapter's normalized_text must parse as a JSON object, otherwise the next adapter answers.
Each model adapter has its own circuit breaker (N failures in a row -> skipped for `open_seconds`, then one
trial call). Every skip or failure is recorded as `ai_fallback` (a later adapter answered) or
`ai_unavailable` (no adapter answered); `status()` reports the chain for /system/status and the UI.
"""

from __future__ import annotations

import json
import re
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from chabagan.application.ports.reasoning import (
    IntentRequest,
    LogClassificationRequest,
    NarrativeRequest,
    OwnerRequest,
    Reasoning,
    ReasoningResult,
)

ALWAYS_ON = ("rules",)  # never behind a breaker: the deterministic last answer

# output guardrail, schema part: the keys each call's answer must carry (extra keys are allowed)
INTENTS = ("deliberate", "mistake", "unclear")


def schema_error(call_name: str, data: dict[str, Any]) -> str | None:
    if call_name == "classify_logs":
        lines = data.get("lines")
        if not isinstance(lines, list) or not all(isinstance(x, dict) and x.get("ref") for x in lines):
            return "schema: 'lines' must list objects with a ref"
    elif call_name == "judge_intent":
        if data.get("intent") not in INTENTS:
            return f"schema: 'intent' must be one of {list(INTENTS)}"
    elif call_name == "correlate_owner":
        if "caller" not in data or "callee" not in data:
            return "schema: 'caller' and 'callee' are required"
    elif call_name == "narrate" and not str(data.get("narrative") or "").strip():
        return "schema: 'narrative' must be text"
    return None


@dataclass(frozen=True)
class GuardedAnswer:
    data: dict[str, Any]
    produced_by: str  # adapter that answered ("gemini_live", "rules", "fault")
    fallback_from: str | None = None
    injections: list[str] = field(default_factory=list)  # refs whose text matched an injection pattern
    rejected: list[str] = field(default_factory=list)  # "adapter: reason" for outputs the guardrail refused
    model: str | None = None  # the model behind the adapter, e.g. "gemini-3.8-live"; None for rules


@dataclass
class Breaker:
    failures_to_open: int = 3
    open_seconds: float = 60.0
    failures: int = 0
    opened_at: float | None = None
    last_error: str | None = None

    def state(self, now: float) -> str:
        if self.opened_at is None:
            return "closed"
        return "half_open" if now - self.opened_at >= self.open_seconds else "open"

    def allows(self, now: float) -> bool:
        return self.state(now) != "open"

    def success(self) -> None:
        self.failures, self.opened_at, self.last_error = 0, None, None

    def failure(self, now: float, why: str) -> None:
        self.failures += 1
        self.last_error = why
        if self.failures >= self.failures_to_open or self.opened_at is not None:  # a failed trial re-opens
            self.opened_at = now


class GuardedReasoning:
    def __init__(
        self,
        chain: Sequence[Reasoning],
        injection_patterns: Sequence[str] = (),
        breaker: dict[str, Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not chain:
            raise ValueError("the reasoning chain needs at least the rules adapter")
        self._chain = list(chain)
        self._patterns = [re.compile(p, re.I) for p in injection_patterns]
        cfg = breaker or {}
        self._breakers = {
            a.name: Breaker(int(cfg.get("failures_to_open", 3)), float(cfg.get("open_seconds", 60)))
            for a in self._chain
            if a.name not in ALWAYS_ON
        }
        self._clock = clock
        self.events: deque[dict[str, Any]] = deque(maxlen=50)  # ai_fallback / ai_unavailable, newest last
        self._last: dict[str, Any] | None = None

    def _flag(self, texts: Sequence[tuple[str, str]]) -> list[str]:
        return [ref for ref, text in texts if any(p.search(text) for p in self._patterns)]

    def _ask(
        self, call_name: str, call: Callable[[Reasoning], ReasoningResult], injections: list[str]
    ) -> GuardedAnswer:
        rejected: list[str] = []
        for adapter in self._chain:
            breaker = self._breakers.get(adapter.name)
            now = self._clock()
            if breaker and not breaker.allows(now):
                rejected.append(f"{adapter.name}: circuit open ({breaker.last_error})")
                continue
            try:
                result = call(adapter)
                data = json.loads(result.normalized_text) if result.ok else None
                if isinstance(data, dict):
                    why = schema_error(call_name, data)
                else:
                    why = result.error or "output is not a JSON object"
            except Exception as err:  # an adapter failure never stops the incident
                result, data, why = None, None, f"{type(err).__name__}: {str(err)[:120]}"
            if why is not None:
                rejected.append(f"{adapter.name}: {why}")
                if breaker:
                    breaker.failure(self._clock(), why)
                continue
            if breaker:
                breaker.success()
            assert result is not None and isinstance(data, dict)
            first_failed = rejected[0].split(":", 1)[0] if rejected else None
            produced_by = result.adapter or adapter.name
            if rejected:
                self._event("ai_fallback", call_name, rejected, produced_by)
            self._last = {"call": call_name, "produced_by": produced_by, "model": result.model,
                          "fallback_from": first_failed, "at": _now()}  # fmt: skip
            return GuardedAnswer(data, produced_by, first_failed, injections, rejected, result.model)
        self._event("ai_unavailable", call_name, rejected, None)
        raise RuntimeError("every reasoning adapter failed: " + "; ".join(rejected))

    def _event(self, kind: str, call_name: str, rejected: list[str], answered_by: str | None) -> None:
        self.events.append({"kind": kind, "call": call_name, "rejected": list(rejected),
                            "answered_by": answered_by, "at": _now()})  # fmt: skip

    def status(self) -> dict[str, Any]:
        """AI chain state for /system/status: each adapter, its breaker, the last answer, recent events."""
        now = self._clock()
        adapters = []
        for a in self._chain:
            b = self._breakers.get(a.name)
            adapters.append({
                "name": a.name,
                "model": getattr(a, "model", None),
                "breaker": b.state(now) if b else "always_on",
                "failures": b.failures if b else 0,
                "last_error": b.last_error if b else None,
            })  # fmt: skip
        degraded = any(x["breaker"] == "open" for x in adapters) or bool(
            self._last and self._last.get("fallback_from")
        )
        return {
            "chain": [a.name for a in self._chain],
            "adapters": adapters,
            "state": "degraded" if degraded else "ok",
            "last_answer": self._last,
            "recent_events": list(self.events)[-5:],
        }

    def classify_logs(self, req: LogClassificationRequest) -> GuardedAnswer:
        flagged = self._flag([(line.ref, line.message) for line in req.lines])
        return self._ask("classify_logs", lambda a: a.classify_logs(req), flagged)

    def judge_intent(self, req: IntentRequest) -> GuardedAnswer:
        flagged = self._flag([(req.change_ref, req.message)])
        return self._ask("judge_intent", lambda a: a.judge_intent(req), flagged)

    def correlate_owner(self, req: OwnerRequest) -> GuardedAnswer:
        return self._ask("correlate_owner", lambda a: a.correlate_owner(req), [])

    def narrate(self, req: NarrativeRequest) -> GuardedAnswer:
        return self._ask("narrate", lambda a: a.narrate(req), [])


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
