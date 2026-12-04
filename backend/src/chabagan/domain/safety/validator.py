"""Plan validator (plan 4.11, ET-50)."""

from __future__ import annotations

from collections.abc import Sequence

from chabagan.domain.safety.plan import PlannedAction
from chabagan.domain.shared.errors import ValidationFailed


def plan_problems(actions: Sequence[PlannedAction], *, symptom_service: str) -> list[str]:
    if not actions:
        return ["a plan needs at least one action"]
    problems: list[str] = []
    ordered = sorted(actions, key=lambda a: a.order)
    for a in ordered:
        if not a.allowlisted:
            problems.append(f"action {a.order} ({a.type}) is not on the allowlist")
        if not a.reversibility.strip():
            problems.append(f"action {a.order} ({a.type}) has no reversibility note")
    levels = [a for a in ordered if a.ladder_level is not None]
    for earlier, later in zip(levels, levels[1:], strict=False):
        if later.ladder_level < earlier.ladder_level:
            problems.append(
                f"action {later.order} ({later.type}) is less invasive than "
                f"action {earlier.order} ({earlier.type}); order actions from least to most invasive"
            )
    first = ordered[0]
    if first.type == "restart_pod" and first.target_service == symptom_service:
        problems.append(
            f"the first action must not restart {symptom_service}, the service showing the symptom"
        )
    return problems


def validate_plan(actions: Sequence[PlannedAction], *, symptom_service: str) -> None:
    problems = plan_problems(actions, symptom_service=symptom_service)
    if problems:
        raise ValidationFailed("actions", "; ".join(problems))
