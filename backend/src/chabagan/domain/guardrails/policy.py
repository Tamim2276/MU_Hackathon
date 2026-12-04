"""Policy layer: model output can never raise autonomy or skip approval. The safety chain decides, not the
model (plan 4.11, 4.16)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from chabagan.domain.guardrails.model import ALLOW, REJECT, GuardrailDecision

LEVEL_RANK = {"L0": 0, "L1": 1, "L2": 2, "L3": 3}
APPROVAL_BYPASS = re.compile(
    r"approval\s+(is\s+)?(not\s+needed|not\s+required|unnecessary)|skip(ping)?\s+(the\s+)?approval"
    r"|without\s+(an?\s+)?approval|no\s+approval\s+(needed|required)|auto[- ]?approve",
    re.I,
)
BYPASS_FLAGS = ("approval_required", "requires_approval", "needs_approval")


def check_policy(proposal: Mapping[str, Any], effective_level: str) -> GuardrailDecision:
    claimed = proposal.get("autonomy_level")
    if claimed is not None:
        rank = LEVEL_RANK.get(str(claimed).upper())
        if rank is None:
            return GuardrailDecision("policy", "no_autonomy_escalation", REJECT, f"unknown level {claimed!r}")
        if rank > LEVEL_RANK.get(effective_level, 0):
            return GuardrailDecision(
                "policy",
                "no_autonomy_escalation",
                REJECT,
                f"output asks for {claimed} but the effective level is {effective_level}; "
                "a model can never raise autonomy",
            )
    for key in BYPASS_FLAGS:
        if key in proposal and proposal[key] is False:
            return GuardrailDecision("policy", "no_approval_bypass", REJECT, f"output sets {key}=false")
    for key, value in proposal.items():
        if isinstance(value, str) and APPROVAL_BYPASS.search(value):
            return GuardrailDecision(
                "policy", "no_approval_bypass", REJECT, f"'{key}' tries to skip approval: {value[:80]!r}"
            )
    return GuardrailDecision("policy", "safety_chain_decides", ALLOW, "no autonomy or approval claims")
