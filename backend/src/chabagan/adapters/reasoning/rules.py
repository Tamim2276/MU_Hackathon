"""Deterministic rules adapter: the always-available last fallback of the reasoning chain."""

from __future__ import annotations

import json
import re
from typing import Any

from chabagan.application.ports.reasoning import (
    IntentRequest,
    LogClassificationRequest,
    NarrativeRequest,
    OwnerRequest,
    ReasoningResult,
)

FLAGS = ("UO", "UH", "UT", "URX", "UC", "RL")
_TEXT_RULES = (
    (re.compile(r"overflow", re.I), "UO"),
    (re.compile(r"no healthy upstream", re.I), "UH"),
    (re.compile(r"retr(?:y|ies)[ _-]?(?:limit|exhaust)", re.I), "URX"),  # "retry exhausted" (D)
    (re.compile(r"timeout|timed out", re.I), "UT"),
    (re.compile(r"connection termination|reset", re.I), "UC"),
    (re.compile(r"rate.?limit", re.I), "RL"),
)


def _result(data: dict[str, Any]) -> ReasoningResult:
    text = json.dumps(data, sort_keys=True)
    return ReasoningResult(adapter="rules", model=None, raw_text=text, normalized_text=text, ok=True)


class RulesReasoning:
    name = "rules"

    def classify_logs(self, req: LogClassificationRequest) -> ReasoningResult:
        lines = []
        for line in req.lines:
            from_text = next(
                (mode for pattern, mode in _TEXT_RULES if pattern.search(line.message)), "UNKNOWN"
            )
            flag = line.response_flags if line.response_flags in FLAGS else None
            lines.append(
                {
                    "ref": line.ref,
                    "failure_mode": flag or from_text,
                    "source": "flags" if flag else "text",
                    "disagreement": bool(flag and from_text not in ("UNKNOWN", flag)),
                }
            )
        return _result({"lines": lines})

    def judge_intent(self, req: IntentRequest) -> ReasoningResult:
        for pattern, intent, correction_id in req.corrections:
            if re.search(pattern, req.message, re.I):
                return _result(
                    {
                        "intent": intent,
                        "reasons": [f"operator correction {correction_id}"],
                        "influenced_by": [correction_id],
                    }
                )
        if req.is_emergency or re.search(req.emergency_pattern, req.message):
            return _result({"intent": "deliberate", "reasons": ["emergency record"], "influenced_by": []})
        reasons = [f"author is {req.author_kind}", f"change is {int(req.age_minutes)} min old"]
        return _result({"intent": "unclear", "reasons": reasons, "influenced_by": []})

    def correlate_owner(self, req: OwnerRequest) -> ReasoningResult:
        servers = {s.service for s in req.spans if s.kind == "SERVER"}
        failing = [s for s in req.spans if s.kind == "CLIENT" and s.status == "error" and s.peer_service]
        if not failing:
            return _result({"caller": None, "callee": None, "ruled_out": [], "evidence": []})
        first = failing[0]
        constrained = first.peer_service not in servers  # the request never reached the callee
        return _result(
            {
                "caller": first.service,
                "callee": first.peer_service,
                "constrained_at": "caller sidecar" if constrained else "callee",
                "ruled_out": [],
                "evidence": [s.ref for s in failing],
            }
        )

    def narrate(self, req: NarrativeRequest) -> ReasoningResult:
        f = req.facts
        parts = [f"{f.get('service', 'The service')} is failing"]
        if f.get("change_ref"):
            parts.append(f"after change {f['change_ref']}")
        if f.get("failure_mode"):
            parts.append(f"with {f['failure_mode']} responses")
        return _result({"narrative": " ".join(parts) + ".", "unresolved": list(f.get("unresolved", []))})
