"""GuardedReasoning: the one door to AI for every stage (plan 4.9, 4.16).

R3 ships it rules-only; R6 adds Gemini Live and Qwen2.5 in front of the rules adapter.
Input layer: untrusted text is scanned for injection patterns (flagged, never obeyed).
Output layer: the adapter's normalized_text must parse as a JSON object, otherwise the
next adapter in the chain answers; the rules adapter is always the last one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from chabagan.application.ports.reasoning import (
    IntentRequest,
    LogClassificationRequest,
    NarrativeRequest,
    OwnerRequest,
    Reasoning,
    ReasoningResult,
)


@dataclass(frozen=True)
class GuardedAnswer:
    data: dict[str, Any]
    produced_by: str  # adapter name that answered
    fallback_from: str | None = None
    injections: list[str] = field(default_factory=list)  # refs whose text matched an injection pattern
    rejected: list[str] = field(default_factory=list)  # "adapter: reason" for outputs the guardrail refused


class GuardedReasoning:
    def __init__(self, chain: Sequence[Reasoning], injection_patterns: Sequence[str] = ()) -> None:
        if not chain:
            raise ValueError("the reasoning chain needs at least the rules adapter")
        self._chain = list(chain)
        self._patterns = [re.compile(p, re.I) for p in injection_patterns]

    def _flag(self, texts: Sequence[tuple[str, str]]) -> list[str]:
        return [ref for ref, text in texts if any(p.search(text) for p in self._patterns)]

    def _ask(self, call: Callable[[Reasoning], ReasoningResult], injections: list[str]) -> GuardedAnswer:
        rejected: list[str] = []
        for adapter in self._chain:
            try:
                result = call(adapter)
                data = json.loads(result.normalized_text) if result.ok else None
            except Exception as err:  # an adapter failure never stops the incident
                rejected.append(f"{adapter.name}: {type(err).__name__}")
                continue
            if not isinstance(data, dict):
                rejected.append(f"{adapter.name}: output is not a JSON object")
                continue
            first_failed = rejected[0].split(":", 1)[0] if rejected else None
            return GuardedAnswer(data, adapter.name, first_failed, injections, rejected)
        raise RuntimeError("every reasoning adapter failed: " + "; ".join(rejected))

    def classify_logs(self, req: LogClassificationRequest) -> GuardedAnswer:
        flagged = self._flag([(line.ref, line.message) for line in req.lines])
        return self._ask(lambda a: a.classify_logs(req), flagged)

    def judge_intent(self, req: IntentRequest) -> GuardedAnswer:
        flagged = self._flag([(req.change_ref, req.message)])
        return self._ask(lambda a: a.judge_intent(req), flagged)

    def correlate_owner(self, req: OwnerRequest) -> GuardedAnswer:
        return self._ask(lambda a: a.correlate_owner(req), [])

    def narrate(self, req: NarrativeRequest) -> GuardedAnswer:
        return self._ask(lambda a: a.narrate(req), [])
