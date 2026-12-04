"""In-memory UnitOfWork: the stores live as long as the factory; a failed block is undone."""

from __future__ import annotations

import copy
import threading
from collections.abc import Callable
from typing import Any

from chabagan.adapters.persistence.memory.events import InMemoryEventStore
from chabagan.adapters.persistence.memory.executions import InMemoryExecutionStore
from chabagan.adapters.persistence.memory.idempotency import InMemoryIdempotencyStore
from chabagan.adapters.persistence.memory.incidents import InMemoryIdAllocator, InMemoryIncidentProjection
from chabagan.adapters.persistence.memory.outbox import InMemoryOutbox
from chabagan.adapters.persistence.memory.plans import InMemoryPlanStore

# (store attribute, its internal state attributes) saved on enter and put back on error.
_STATE = {
    "events": ("_streams", "_next_id"),
    "outbox": ("_ready", "_claimed", "_next_id"),
    "idempotency": ("_items",),
    "projection": ("rows",),
    "ids": ("counters",),
    "plans": ("items", "records"),
    "executions": ("items",),
}


def _copy_two_levels(value: Any) -> Any:
    """Containers are copied two levels deep; the stored records themselves are immutable."""
    if isinstance(value, dict):
        return {k: copy.copy(v) for k, v in value.items()}
    return value


class InMemoryUnitOfWork:
    def __init__(
        self,
        events: InMemoryEventStore,
        outbox: InMemoryOutbox,
        idempotency: InMemoryIdempotencyStore,
        projection: InMemoryIncidentProjection,
        ids: InMemoryIdAllocator,
        plans: InMemoryPlanStore,
        executions: InMemoryExecutionStore,
        lock: threading.RLock,
    ) -> None:
        self.executions = executions
        self.plans = plans
        self.events = events
        self.outbox = outbox
        self.idempotency = idempotency
        self.projection = projection
        self.ids = ids
        self._lock = lock
        self._saved: dict[str, dict[str, Any]] = {}

    @classmethod
    def factory(cls) -> Callable[[], InMemoryUnitOfWork]:
        parts = (
            InMemoryEventStore(),
            InMemoryOutbox(),
            InMemoryIdempotencyStore(),
            InMemoryIncidentProjection(),
            InMemoryIdAllocator(),
            InMemoryPlanStore(),
            InMemoryExecutionStore(),
            threading.RLock(),
        )
        return lambda: cls(*parts)

    def __enter__(self) -> InMemoryUnitOfWork:
        self._lock.acquire()  # one unit of work at a time, like a serialisable transaction
        self._saved = {
            name: {attr: _copy_two_levels(getattr(getattr(self, name), attr)) for attr in attrs}
            for name, attrs in _STATE.items()
        }
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            if exc_type is not None:
                for name, attrs in self._saved.items():
                    for attr, value in attrs.items():
                        setattr(getattr(self, name), attr, value)
        finally:
            self._saved = {}
            self._lock.release()
