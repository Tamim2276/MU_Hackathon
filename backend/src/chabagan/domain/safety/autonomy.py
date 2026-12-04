"""Autonomy policy (plan 4.11): the effective level is the lowest that applies; kill switch -> L0."""

from __future__ import annotations

from chabagan.domain.safety.levels import AutonomyLevel


def effective_autonomy(
    *,
    per_action: AutonomyLevel | None,
    incident_override: AutonomyLevel | None,
    global_default: AutonomyLevel,
    kill_switch: bool = False,
) -> AutonomyLevel:
    if kill_switch:
        return AutonomyLevel.L0
    return min(level for level in (per_action, incident_override, global_default) if level is not None)
