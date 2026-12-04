"""EventStore port (plan 4.6): the append-only audit trail of every decision."""

from __future__ import annotations

from typing import Protocol

from chabagan.domain.shared.events import DomainEvent, RecordedEvent


class ConcurrencyConflict(Exception):
    """Someone else appended to the stream first; reload and try again."""

    def __init__(self, stream_id: str, expected: int, actual: int) -> None:
        super().__init__(f"stream {stream_id}: expected version {expected}, found {actual}")
        self.stream_id = stream_id
        self.expected = expected
        self.actual = actual


class StoreUnavailable(Exception):
    """The audit trail cannot be reached; the API switches to READ_ONLY_MODE (14C-2)."""


class EventStore(Protocol):
    def append(self, stream_id: str, events: list[DomainEvent], expected_version: int | None) -> int: ...
    def load(self, stream_id: str) -> list[RecordedEvent]: ...
    def history(
        self, record_id: str
    ) -> list[RecordedEvent]: ...  # any incident / plan / action / execution id
    def probe(self) -> None: ...  # raises StoreUnavailable when the audit trail is down (fail closed)
