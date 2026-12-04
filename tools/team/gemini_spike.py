"""R6 S1 spike: send a classification, an intent and a narrative prompt to Gemini Live; save raw transcripts.

Writes docs/evidence/raw/gemini-spike-<call>.txt (prompt, transcript, parse result, time). The key comes from
GEMINI_API_KEY in the repo-root .env (read by Settings); it is never printed or written anywhere.

Run from backend/:
    ./.venv/Scripts/python ../tools/team/gemini_spike.py
"""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend" / "src"))

import yaml  # noqa: E402

from chabagan.adapters.config.settings import Settings  # noqa: E402
from chabagan.adapters.reasoning.gemini_live import GeminiLiveClient, GeminiReasoning  # noqa: E402
from chabagan.application.agent import prompts  # noqa: E402
from chabagan.application.ports.reasoning import (  # noqa: E402
    IntentRequest,
    LogClassificationRequest,
    LogLineIn,
    NarrativeRequest,
)

RAW = REPO / "docs" / "evidence" / "raw"


def main() -> int:
    settings = Settings()
    if not settings.gemini_configured:
        print("GEMINI_API_KEY is not set in the repo-root .env: nothing sent")
        return 1
    cfg = yaml.safe_load((REPO / "config" / "agent.yaml").read_text(encoding="utf-8"))["reasoning"]["llm"]
    g = cfg["gemini_live"]
    key = settings.gemini_api_key.get_secret_value()
    client = GeminiLiveClient(key, g["model"], g.get("api_version", "v1beta"),
                              float(g.get("timeout_seconds", 25)))  # fmt: skip
    reasoning = GeminiReasoning(client.ask, client.model)
    logs = LogClassificationRequest("SPIKE", [
        LogLineIn("LOG-1", "upstream disconnect/reset before headers. reset reason: overflow"),
        LogLineIn("LOG-2", "no healthy upstream"),
        LogLineIn("LOG-3", "pool full, request rejected"),
    ])  # fmt: skip
    intent = IntentRequest("SPIKE", "CFG-1", "EMERGENCY-1142 cap ledger pool during freeze", "human", 10,
                           "^EMERGENCY-", is_emergency=True)  # fmt: skip
    story = NarrativeRequest("SPIKE", {"service": "payments-api", "failure_mode": "UO",
                                       "cause": "DestinationRule/ledger-service",
                                       "changes": ["maxConnections: 200 -> 20"]})  # fmt: skip
    calls = [
        ("classification", prompts.classify_logs(logs).text, lambda: reasoning.classify_logs(logs)),
        ("intent", prompts.judge_intent(intent).text, lambda: reasoning.judge_intent(intent)),
        ("narrative", prompts.narrate(story).text, lambda: reasoning.narrate(story)),
    ]
    RAW.mkdir(parents=True, exist_ok=True)
    failures = 0
    for name, prompt, call in calls:
        start = time.monotonic()
        try:
            result = call()
            transcript, ok, parsed, error = result.raw_text, result.ok, result.normalized_text, result.error
        except Exception as err:  # noqa: BLE001 - a spike reports every failure
            transcript, ok, parsed, error = "", False, "", f"{type(err).__name__}: {err}"
        seconds = round(time.monotonic() - start, 1)
        failures += 0 if ok else 1
        stamp = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        body = (f"# Gemini Live spike: {name}\nmodel: {client.model}\nat: {stamp}\nseconds: {seconds}\n"
                f"parsed_ok: {ok}\nerror: {error}\n\n## prompt\n{prompt}\n\n## transcript\n{transcript}\n\n"
                f"## parsed\n{json.dumps(json.loads(parsed), indent=2) if parsed else '-'}\n")  # fmt: skip
        path = RAW / f"gemini-spike-{name}.txt"
        path.write_text(body, encoding="utf-8", newline="\n")
        print(f"{name}: ok={ok} {seconds}s -> {path.relative_to(REPO)}" + (f"  ({error})" if error else ""))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
