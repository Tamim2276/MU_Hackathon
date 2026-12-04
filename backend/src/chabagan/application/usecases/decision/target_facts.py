"""GuardFacts from the run's own data: the target's last change and the controllers that own it.

The change events (Yeaser's ChangeEventQuery) name the repository and path of each changed object;
a controller whose path covers them owns the target. Its deny windows are evaluated on the
scenario clock. Used by the safety guards (self_heal_owner, sync_window, human_recency,
emergency_record) and by the controller simulator.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol

from chabagan.application.ports.context import PlatformContext
from chabagan.application.ports.telemetry import ChangeEventQuery
from chabagan.application.usecases.decision.plans import TargetFacts
from chabagan.domain.remediation.gitops import active_deny_end, owns
from chabagan.domain.safety import LastChange, PlannedAction
from chabagan.domain.safety.context import Controller
from chabagan.domain.telemetry.models import ChangeEvent

EARLIEST = datetime(1970, 1, 1, tzinfo=UTC)
LATEST = datetime(9999, 1, 1, tzinfo=UTC)


class Clock(Protocol):
    def now(self, run_id: str | None = None) -> datetime: ...


class PlatformFacts:
    def __init__(self, platform: PlatformContext, changes: ChangeEventQuery, clock: Clock) -> None:
        self._platform = platform
        self._changes = changes
        self._clock = clock

    def facts(self, run_id: str, action: PlannedAction) -> TargetFacts:
        try:
            events = self._changes.changes(run_id, EARLIEST, LATEST).items
            controllers = self._platform.controllers(run_id)
        except KeyError:  # a run this process does not know: no facts, the guards decide without them
            return TargetFacts()
        mine = sorted((e for e in events if e.target == action.target), key=lambda e: e.at)
        last = mine[-1] if mine else None
        now = self._clock.now(run_id)
        return TargetFacts(
            last_change=_last_change(last) if last else None,
            controllers=[
                Controller(
                    name=c.name,
                    kind=c.kind,
                    owns_target=any(owns(c, e.repo, e.path) for e in mine),
                    self_heal=c.self_heal,
                    revert_within_seconds=c.revert_within_seconds,
                    interval_seconds=c.interval_seconds,
                    deny_window_ends=active_deny_end(c, now),
                    backoff_seconds=tuple(c.backoff_seconds),
                )
                for c in controllers
            ],
        )


def _last_change(e: ChangeEvent) -> LastChange:
    author: Any = e.author
    return LastChange(
        author=author.id if author else "unknown",
        author_kind=author.kind if author else "unknown",
        changed_at=e.committed_at or e.at,
        message=e.message or "",
        is_emergency=bool(e.is_emergency),
        change_record=e.change_record,
    )
