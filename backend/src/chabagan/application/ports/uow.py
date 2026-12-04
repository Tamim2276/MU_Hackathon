"""UnitOfWork port (plan 4.6): commit on success, roll back on error."""

from __future__ import annotations

from typing import Any, Protocol

from chabagan.application.ports.events import EventStore
from chabagan.application.ports.idempotency import IdempotencyStore
from chabagan.application.ports.outbox import Outbox
from chabagan.domain.lifecycle import Incident


class IncidentReadModel(Protocol):
    """The `incidents` projection: fast reads, rebuildable from history."""

    def update(self, incident: Incident) -> None: ...
    def get(self, incident_id: str) -> dict[str, Any] | None: ...
    def find_open(self, run_id: str, group_key: str) -> str | None: ...  # newest not RESOLVED
    def list(
        self,
        *,
        status: str | None = None,
        severity: str | None = None,
        service: str | None = None,
        run_id: str | None = None,
    ) -> list[dict[str, Any]]: ...  # newest first


class IdAllocator(Protocol):
    def next(self, prefix: str) -> str: ...  # "INC" -> "INC-0001", then "INC-0002", ...


class UnitOfWork(Protocol):
    events: EventStore
    outbox: Outbox
    idempotency: IdempotencyStore
    projection: IncidentReadModel
    ids: IdAllocator

    def __enter__(self) -> UnitOfWork: ...
    def __exit__(self, *exc: Any) -> None: ...
