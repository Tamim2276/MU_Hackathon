"""Decision-side flags for /system/status (14C-2): is the audit trail writable, are we read-only,
how deep and how old is the action queue. Ariful's /system/status router reads `decision_status`."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from chabagan.application.ports.events import StoreUnavailable
from chabagan.application.ports.uow import UnitOfWork


def _wall() -> datetime:
    return datetime.now(UTC)


class DecisionStatus:
    def __init__(self, uow_factory: Callable[[], UnitOfWork], now: Callable[[], datetime] = _wall) -> None:
        self.uow_factory = uow_factory
        self._now = now

    def flags(self) -> dict[str, Any]:
        writable, reason = True, None
        depth, oldest = 0, None
        try:
            with self.uow_factory() as uow:
                depth, oldest = uow.outbox.backlog()
                uow.events.probe()
        except StoreUnavailable as err:
            writable, reason = False, str(err)
        return {
            "event_store_writable": writable,
            "read_only": not writable,  # remediation disabled, analysis keeps working
            "read_only_reason": reason,
            "outbox": {
                "depth": depth,
                "oldest_age_s": int((self._now() - oldest).total_seconds()) if oldest else 0,
            },
        }
