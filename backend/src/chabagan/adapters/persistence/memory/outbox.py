"""In-memory Outbox: claim hands each ready message to one worker; fail schedules a retry."""

from __future__ import annotations

import copy
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from chabagan.application.ports.outbox import OutboxMessage


def _utc_now() -> datetime:
    return datetime.now(UTC)


class InMemoryOutbox:
    def __init__(self, now: Callable[[], datetime] = _utc_now) -> None:
        self._now = now
        self._ready: dict[int, OutboxMessage] = {}
        self._claimed: dict[int, tuple[str, OutboxMessage, datetime]] = {}
        self._created: dict[int, datetime] = {}
        self._next_id = 1
        self._lock = threading.Lock()

    def enqueue(self, topic: str, key: str, payload: dict) -> None:
        with self._lock:
            message = OutboxMessage(
                id=self._next_id,
                topic=topic,
                key=key,
                payload=copy.deepcopy(payload),
                attempts=0,
                available_at=self._now(),
            )
            self._ready[message.id] = message
            self._created[message.id] = message.available_at
            self._next_id += 1

    def claim(
        self, worker_id: str, limit: int, topics: frozenset[str] | None = None, lease_seconds: int = 60
    ) -> list[OutboxMessage]:
        now = self._now()
        with self._lock:
            for mid, (_, message, at) in list(self._claimed.items()):  # lease expired: the worker died
                if at + timedelta(seconds=lease_seconds) <= now:
                    del self._claimed[mid]
                    self._ready[mid] = message
            ready = sorted(
                (
                    m
                    for m in self._ready.values()
                    if m.available_at <= now and (topics is None or m.topic in topics)
                ),
                key=lambda m: m.id,
            )[:limit]
            claimed = []
            for message in ready:
                del self._ready[message.id]
                taken = replace(message, attempts=message.attempts + 1)
                self._claimed[message.id] = (worker_id, taken, now)
                claimed.append(taken)
            return claimed

    def done(self, message_id: int) -> None:
        with self._lock:
            self._claimed.pop(message_id, None)
            self._created.pop(message_id, None)

    def fail(self, message_id: int, error: str, retry_in_seconds: int) -> None:
        with self._lock:
            _, message, _ = self._claimed.pop(message_id)
            self._ready[message_id] = replace(
                message, last_error=error, available_at=self._now() + timedelta(seconds=retry_in_seconds)
            )

    def pending(self) -> list[OutboxMessage]:
        """For tests: every message not yet done."""
        with self._lock:
            return sorted(
                [*self._ready.values(), *(m for _, m, _ in self._claimed.values())], key=lambda m: m.id
            )

    def backlog(self) -> tuple[int, datetime | None]:
        with self._lock:
            return len(self._created), min(self._created.values(), default=None)
