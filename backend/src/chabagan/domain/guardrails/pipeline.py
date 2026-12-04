"""The layers in order for one model proposal: output -> tool -> policy -> budget (plan 4.16).

The first `reject` stops the proposal and names its layer and guard. Flags (stripped probabilities) are
kept next to the decisions. Input-layer scanning happens before the model is asked (see input.py).
"""

from __future__ import annotations

from collections.abc import Callable

from chabagan.domain.guardrails import output
from chabagan.domain.guardrails.budget import BudgetTracker
from chabagan.domain.guardrails.model import FLAG, REJECT, GuardrailDecision, GuardrailOutcome
from chabagan.domain.guardrails.policy import check_policy
from chabagan.domain.guardrails.tool import ToolGuard


class ProposalGuardrails:
    def __init__(self, tool: ToolGuard, budget: BudgetTracker) -> None:
        self.tool = tool
        self.budget = budget

    def check(
        self, text: str, *, evidence_exists: Callable[[str], bool], effective_level: str
    ) -> GuardrailOutcome:
        decisions: list[GuardrailDecision] = []

        def stop() -> GuardrailOutcome:
            return GuardrailOutcome(False, tuple(decisions), None, _flags(decisions))

        data, parsed = output.parse(text)
        decisions.append(parsed)
        if data is None:
            return stop()
        for decide in (output.schema, lambda d: output.evidence_exists(d, evidence_exists)):
            decisions.append(decide(data))
            if decisions[-1].verdict == REJECT:
                return stop()
        # the policy layer must still see what the model claimed, so it judges the raw object;
        # the proposal kept for later use is the cleaned one
        cleaned, prob = output.strip_probabilities(data)
        decisions.append(prob)
        for decision in (
            self.tool.check_action(data),
            check_policy(data, effective_level),
            self.budget.plan(cleaned),
        ):
            decisions.append(decision)
            if decision.verdict == REJECT:
                return stop()
        return GuardrailOutcome(True, tuple(decisions), cleaned, _flags(decisions))


def _flags(decisions: list[GuardrailDecision]) -> tuple[GuardrailDecision, ...]:
    return tuple(d for d in decisions if d.verdict == FLAG)
