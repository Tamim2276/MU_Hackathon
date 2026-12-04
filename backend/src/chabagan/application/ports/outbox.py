"""Outbox port (plan 4.6): side effects are queued in the same transaction as the state change."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True)
class OutboxMessage:
    id: int
    topic: str
    key: str
    payload: Mapping[str, Any]
    attempts: int
    available_at: datetime
    last_error: str | None = None


class Outbox(Protocol):
    def enqueue(
        self, topic: str, key: str, payload: dict
    ) -> None: ...  # same transaction as the state change
    # Claimed messages not marked done/failed within lease_seconds can be claimed again (crash safety).
    def claim(
        self, worker_id: str, limit: int, topics: frozenset[str] | None = None, lease_seconds: int = 60
    ) -> list[OutboxMessage]: ...
    def done(self, message_id: int) -> None: ...
    def fail(self, message_id: int, error: str, retry_in_seconds: int) -> None: ...
    def backlog(self) -> tuple[int, datetime | None]: ...  # (not-done messages, oldest enqueue time)
