"""Chain of Responsibility: every guard runs in config order, every verdict is kept (plan 4.11).

Decision: any refuse -> refuse; else holds approved by a named human for the exact
arguments hash -> allow; else any hold -> hold; else allow.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from chabagan.domain.safety.catalogue import SafetyConfig
from chabagan.domain.safety.context import GuardContext
from chabagan.domain.safety.guards import GUARDS, Guard
from chabagan.domain.safety.plan import PlannedAction
from chabagan.domain.shared.errors import ValidationFailed


class SafetyChain:
    def __init__(self, guards: list[Guard]) -> None:
        self.guards = guards

    @classmethod
    def from_config(cls, config: SafetyConfig, registry: Mapping[str, type[Guard]] = GUARDS) -> SafetyChain:
        unknown = [name for name in config.guards if name not in registry]
        if unknown:
            raise ValidationFailed("guards", f"unknown guard(s) {unknown}; known: {sorted(registry)}")
        return cls([registry[name](config.emergency_pattern) for name in config.guards])

    def evaluate(self, action: PlannedAction, ctx: GuardContext) -> PlannedAction:
        current = replace(action, verdicts=())
        for guard in self.guards:
            current = replace(current, verdicts=(*current.verdicts, guard.check(current, ctx)))
        return replace(current, decision=self._decide(current))

    @staticmethod
    def _decide(action: PlannedAction) -> str:
        outcomes = {v.guard: v.outcome for v in action.verdicts}
        if "refuse" in outcomes.values():
            return "refuse"
        holds = [g for g, o in outcomes.items() if o == "hold" and g != "approval"]
        if holds and outcomes.get("approval") == "pass":
            return "allow"
        return "hold" if "hold" in outcomes.values() else "allow"
