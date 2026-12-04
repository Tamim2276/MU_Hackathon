"""Supervisor routing (plan 4.15): the AI may suggest the next agent; code allows it only from ALLOWED_MOVES.

Hub and spokes: START -> supervisor -> one specialist -> supervisor -> ... -> END. Specialists never call
each other. The first move in each row is the default (used when there is no suggestion or it is refused).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

SPECIALISTS = (
    "triage",
    "investigator",
    "attribution",
    "impact",
    "planner",
    "executor",
    "verifier",
    "learner",
)
END_MOVES = ("waiting_human", "escalate", "done", "stop")

ALLOWED_MOVES: dict[str, tuple[str, ...]] = {
    "new": ("triage",),
    "users_fine": ("done",),
    "users_hurt": ("investigator",),
    "investigated": ("attribution", "investigator"),
    "cause_found": ("impact", "investigator"),
    "cause_missing": ("waiting_human", "investigator"),
    "impact_known": ("planner",),
    "plan_allowed": ("executor", "planner"),
    "plan_held": ("waiting_human",),
    "plan_refused": ("escalate",),
    "acted": ("verifier",),
    "verifying": ("waiting_human",),  # the verifier loop measures recovery over the hold period
    "not_recovered": ("planner", "escalate"),
    "recovered": ("learner",),
    "learned": ("done",),
    "escalated": ("done",),
    "taken_over": ("stop",),
}

# Which tools each specialist may call (on top of the global allowlist in agent.yaml).
AGENT_TOOLS: dict[str, frozenset[str]] = {
    "triage": frozenset({"evaluate_slo"}),
    "investigator": frozenset({"query_metrics", "query_logs", "get_trace", "list_changes", "get_revision"}),
    "attribution": frozenset({"propose_attribution", "ask_operator"}),
    "impact": frozenset({"evaluate_slo"}),
    "planner": frozenset({"propose_plan"}),
    "executor": frozenset({"apply_simulated_action", "open_revert_pr"}),
    "verifier": frozenset({"evaluate_slo"}),
    "learner": frozenset(),
}


@dataclass(frozen=True)
class RouteDecision:
    situation: str
    suggested: str | None
    chosen: str
    allowed: bool  # False when a suggestion was refused (the default move was used instead)
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "situation": self.situation,
            "suggested": self.suggested,
            "chosen": self.chosen,
            "allowed": self.allowed,
            "reason": self.reason,
        }


def situation(status: str, facts: Mapping[str, Any]) -> str:
    """The supervisor's view of the incident: its decision status plus what this run already learned."""
    if facts.get("taken_over"):
        return "taken_over"
    if status in ("DETECTED", "ATTRIBUTING"):
        if not facts.get("triaged"):
            return "new"
        if facts.get("users_hurt") is False:
            return "users_fine"
        return "investigated" if facts.get("investigated") else "users_hurt"
    if status == "NEEDS_REVIEW":
        return "cause_missing"
    if status == "ATTRIBUTED":
        return "impact_known" if facts.get("impact_known") else "cause_found"
    if status == "PLANNING":
        return "not_recovered" if facts.get("verification_failed") else "impact_known"
    if status == "AWAITING_APPROVAL":
        return "plan_allowed" if facts.get("approved") else "plan_held"
    if status == "EXECUTING":
        if not facts.get("executed"):
            return "plan_allowed"
        # dispatched; once the verifier has looked, the worker applies it and the verifier loop takes over
        return "verifying" if facts.get("verified_once") else "acted"
    if status == "VERIFYING":
        return "verifying" if facts.get("verified_once") else "acted"
    if status == "RESOLVED":
        return "learned" if facts.get("learned") else "recovered"
    if status == "ESCALATED":
        return "plan_refused" if facts.get("refused_now") else "escalated"
    return "escalated"


def choose(sit: str, suggested: str | None) -> RouteDecision:
    """Code allows: a suggestion outside ALLOWED_MOVES[sit] is refused and the default move is used."""
    allowed = ALLOWED_MOVES.get(sit, ("stop",))
    default = allowed[0]
    if suggested is None:
        return RouteDecision(sit, None, default, True, f"default move after {sit}")
    if suggested in allowed:
        return RouteDecision(sit, suggested, suggested, True, f"{suggested} is allowed after {sit}")
    return RouteDecision(
        sit,
        suggested,
        default,
        False,
        f"{suggested} is not an allowed move after {sit} (allowed: {', '.join(allowed)}); used {default}",
    )
