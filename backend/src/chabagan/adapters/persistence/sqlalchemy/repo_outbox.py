"""PostgreSQL Outbox (table outbox, plan 5.5): SKIP LOCKED so two workers never take the same message."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from chabagan.adapters.persistence.sqlalchemy.models.incidents import OutboxRow
from chabagan.adapters.persistence.sqlalchemy.repo_events import _jsonable
from chabagan.application.ports.outbox import OutboxMessage


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _message(row: OutboxRow) -> OutboxMessage:
    return OutboxMessage(
        id=row.id,
        topic=row.topic,
        key=row.key,
        payload=row.payload,
        attempts=row.attempts,
        available_at=row.available_at,
        last_error=row.last_error,
    )


class SqlOutbox:
    def __init__(self, session: Session, now: Callable[[], datetime] = _utc_now) -> None:
        self._s = session
        self._now = now

    def enqueue(self, topic: str, key: str, payload: dict) -> None:
        now = self._now()
        self._s.add(
            OutboxRow(
                topic=topic, key=key, payload=_jsonable(payload), created_at=now, available_at=now, attempts=0
            )
        )
        self._s.flush()

    def claim(
        self, worker_id: str, limit: int, topics: frozenset[str] | None = None, lease_seconds: int = 60
    ) -> list[OutboxMessage]:
        now = self._now()
        free = or_(
            OutboxRow.locked_by.is_(None), OutboxRow.locked_at <= now - timedelta(seconds=lease_seconds)
        )
        query = select(OutboxRow).where(OutboxRow.done_at.is_(None), free, OutboxRow.available_at <= now)
        if topics is not None:
            query = query.where(OutboxRow.topic.in_(topics))
        rows = self._s.scalars(
            query.order_by(OutboxRow.id).limit(limit).with_for_update(skip_locked=True)
        ).all()
        for row in rows:
            row.locked_by = worker_id
            row.locked_at = now
            row.attempts += 1
        self._s.flush()
        return [_message(r) for r in rows]

    def done(self, message_id: int) -> None:
        row = self._s.get(OutboxRow, message_id)
        if row is not None:
            row.done_at = self._now()
            row.locked_by = None
            self._s.flush()

    def fail(self, message_id: int, error: str, retry_in_seconds: int) -> None:
        row = self._s.get(OutboxRow, message_id)
        if row is not None:
            row.locked_by = None
            row.locked_at = None
            row.last_error = error
            row.available_at = self._now() + timedelta(seconds=retry_in_seconds)
            self._s.flush()

    def backlog(self) -> tuple[int, datetime | None]:
        depth, oldest = self._s.execute(
            select(func.count(OutboxRow.id), func.min(OutboxRow.created_at)).where(
                OutboxRow.done_at.is_(None)
            )
        ).one()
        return int(depth), oldest
