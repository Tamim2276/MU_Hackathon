"""Fault adapter (plan 4.16, R6 S4): replays `llm-faults.json` outputs in order, as if a model said them.

Each output is returned as raw model text; the output guardrail must reject it so the next adapter answers.
Used by `reasoning.adapter: fault` (demo of the AI-failure path) and by tests.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from chabagan.application.ports.reasoning import ReasoningResult

NAME = "fault"


class FaultReasoning:
    name = NAME
    model = "llm-faults.json"

    def __init__(self, outputs: list[dict[str, Any]]) -> None:
        if not outputs:
            raise ValueError("the fault file has no outputs")
        self._outputs = outputs
        self._next = 0
        self.served: list[str] = []  # fault ids in the order they were returned

    @classmethod
    def from_file(cls, path: str | Path) -> FaultReasoning:
        return cls(json.loads(Path(path).read_text(encoding="utf-8"))["outputs"])

    def _serve(self) -> ReasoningResult:
        out = self._outputs[self._next % len(self._outputs)]
        self._next += 1
        self.served.append(str(out.get("id")))
        raw = str(out.get("raw", ""))
        return ReasoningResult(NAME, self.model, raw, raw, ok=True, error=None)

    def classify_logs(self, req: Any) -> ReasoningResult:
        return self._serve()

    def judge_intent(self, req: Any) -> ReasoningResult:
        return self._serve()

    def correlate_owner(self, req: Any) -> ReasoningResult:
        return self._serve()

    def narrate(self, req: Any) -> ReasoningResult:
        return self._serve()
