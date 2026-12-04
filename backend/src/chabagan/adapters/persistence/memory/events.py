"""In-memory EventStore (tests, demos without a database)."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Any

from chabagan.application.ports.events import ConcurrencyConflict, StoreUnavailable
from chabagan.domain.shared.events import DomainEvent, RecordedEvent


def _mentions(value: Any, record_id: str) -> bool:
    if isinstance(value, str):
        return value == record_id
    if isinstance(value, list | tuple):
        return any(_mentions(v, record_id) for v in value)
    if isinstance(value, Mapping):
        return any(_mentions(v, record_id) for v in value.values())
    return False


class InMemoryEventStore:
    def __init__(self) -> None:
        self._streams: dict[str, list[RecordedEvent]] = {}
        self._next_id = 1
        self._lock = threading.Lock()
        self.available = True  # set False to simulate an audit-trail outage

    def probe(self) -> None:
        if not self.available:
            raise StoreUnavailable("in-memory event store marked unavailable")

    def append(self, stream_id: str, events: list[DomainEvent], expected_version: int | None) -> int:
        self.probe()
        with self._lock:
            stream = self._streams.setdefault(stream_id, [])
            if expected_version is not None and expected_version != len(stream):
                raise ConcurrencyConflict(stream_id, expected_version, len(stream))
            for event in events:
                stream.append(
                    RecordedEvent.from_domain(
                        event, id=f"EVT-{self._next_id:06d}", stream_id=stream_id, seq=len(stream) + 1
                    )
                )
                self._next_id += 1
            return len(stream)

    def load(self, stream_id: str) -> list[RecordedEvent]:
        self.probe()
        return list(self._streams.get(stream_id, []))

    def history(self, record_id: str) -> list[RecordedEvent]:
        self.probe()
        found = [
            e
            for stream in self._streams.values()
            for e in stream
            if e.record_id == record_id or _mentions(e.payload, record_id)
        ]
        return sorted(found, key=lambda e: (e.at, e.id))
