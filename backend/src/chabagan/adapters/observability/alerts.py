"""The platform's three alerts (14B-3, R13): definitions and the fire / clear state machine.

Framework-free. Each alert has a condition, an observation window, a recovery condition, and evidence
stored with every transition. An episode fires when its condition is true and clears only after the
condition has stayed false for the recovery period — so a flapping signal does not open many episodes.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any


@dataclass(frozen=True)
class AlertDefinition:
    name: str
    condition: str
    window_seconds: int
    recovery_condition: str
    recovery_seconds: int


def definitions(worker_stall_seconds: int = 60, heartbeat_stale_seconds: int = 30) -> list[AlertDefinition]:
    """The three alerts of BUILD_PLAN 9.1 A8, thresholds from config/platform.yaml → alerts."""
    return [
        AlertDefinition(
            name="page_burn",
            condition="a paging burn-rate tier fired (indicator decision: page) in the last 5 min",
            window_seconds=300,
            recovery_condition="no paging decision for 5 min",
            recovery_seconds=300,
        ),
        AlertDefinition(
            name="worker_stalled",
            condition=(
                f"worker heartbeat older than {heartbeat_stale_seconds} s (dead-man's switch) "
                f"or the oldest pending outbox row older than {worker_stall_seconds} s"
            ),
            window_seconds=max(heartbeat_stale_seconds, worker_stall_seconds),
            recovery_condition="heartbeat fresh and outbox drained for 1 min",
            recovery_seconds=60,
        ),
        AlertDefinition(
            name="self_heal_reverted_platform_action",
            condition="a self-healing controller reverted a platform change (self_heal_reverted)",
            window_seconds=600,
            recovery_condition="no new revert for 10 min",
            recovery_seconds=600,
        ),
    ]


@dataclass(frozen=True)
class Episode:
    """One firing episode of one alert, as stored in the `alerts` table."""

    name: str
    state: str  # "firing" | "resolved"
    fired_at: datetime
    last_true_at: datetime
    cleared_at: datetime | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    id: int | None = None


@dataclass(frozen=True)
class Check:
    """One evaluation of a condition: true or false, with the evidence that decided it."""

    firing: bool
    evidence: dict[str, Any]


@dataclass(frozen=True)
class Step:
    """What the evaluator must store: a new episode, an updated one, or nothing."""

    kind: str  # "fire" | "keep" | "clear" | "none"
    episode: Episode | None


def step(defn: AlertDefinition, current: Episode | None, check: Check, now: datetime) -> Step:
    """Advance one alert by one evaluation."""
    firing_now = current is not None and current.state == "firing"
    if check.firing:
        if not firing_now:
            return Step("fire", Episode(defn.name, "firing", now, now, None, {"fired": check.evidence}))
        assert current is not None
        evidence = {**current.evidence, "latest": check.evidence}
        return Step("keep", replace(current, last_true_at=now, evidence=evidence))
    if firing_now:
        assert current is not None
        if now - current.last_true_at >= timedelta(seconds=defn.recovery_seconds):
            evidence = {**current.evidence, "cleared": check.evidence}
            return Step("clear", replace(current, state="resolved", cleared_at=now, evidence=evidence))
    return Step("none", current)
