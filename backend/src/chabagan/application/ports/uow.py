"""UnitOfWork port (plan 4.6): commit on success, roll back on error."""

from __future__ import annotations

from typing import Any, Protocol

from chabagan.application.ports.events import EventStore
from chabagan.application.ports.idempotency import IdempotencyStore
from chabagan.application.ports.outbox import Outbox


class UnitOfWork(Protocol):
    events: EventStore
    outbox: Outbox
    idempotency: IdempotencyStore

    def __enter__(self) -> UnitOfWork: ...
    def __exit__(self, *exc: Any) -> None: ...
