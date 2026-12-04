"""PostgreSQL EventStore (table history_events, plan 5.5)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, literal_column, or_, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from chabagan.adapters.persistence.sqlalchemy.models.incidents import HistoryEventRow
from chabagan.application.ports.events import ConcurrencyConflict, StoreUnavailable
from chabagan.domain.shared.events import DomainEvent, RecordedEvent

_STREAM_TYPES = {"INC": "incident", "PLAN": "plan", "REL": "release"}
_ANY_DEPTH_EQUALS = literal_column("'$.** ? (@ == $v)'::jsonpath")


def _jsonable(value: Any) -> Any:
    """JSON round trip; values JSON cannot hold (e.g. datetimes) become strings."""
    return json.loads(json.dumps(value, default=str))


def _stream_type(stream_id: str) -> str:
    return _STREAM_TYPES.get(stream_id.split("-", 1)[0], "other")


def _to_recorded(row: HistoryEventRow) -> RecordedEvent:
    return RecordedEvent(
        id=f"EVT-{row.id:06d}",
        stream_id=row.stream_id,
        seq=row.seq,
        event_type=row.event_type,
        at=row.at,
        actor=row.actor,
        role=row.role,
        record_id=row.record_id,
        note=row.note,
        before=row.before,
        after=row.after,
        payload=row.payload,
    )


class SqlEventStore:
    def __init__(self, session: Session) -> None:
        self._s = session

    def probe(self) -> None:
        try:
            if self._s.get_bind().dialect.name != "postgresql":
                self._s.execute(text("SELECT 1"))
                return
            read_only = self._s.scalar(text("SELECT current_setting('transaction_read_only')"))
        except DBAPIError as err:
            raise StoreUnavailable(str(err.orig)) from err
        if read_only == "on":
            raise StoreUnavailable("the database accepts reads only; the audit trail cannot be written")

    def append(self, stream_id: str, events: list[DomainEvent], expected_version: int | None) -> int:
        try:
            current = self._s.scalar(
                select(func.coalesce(func.max(HistoryEventRow.seq), 0)).where(
                    HistoryEventRow.stream_id == stream_id
                )
            )
            if expected_version is not None and expected_version != current:
                raise ConcurrencyConflict(stream_id, expected_version, current)
            try:
                with self._s.begin_nested():
                    for seq, event in enumerate(events, start=current + 1):
                        self._s.add(
                            HistoryEventRow(
                                stream_id=stream_id,
                                stream_type=_stream_type(stream_id),
                                seq=seq,
                                event_type=event.event_type.value,
                                at=event.at,
                                actor=event.actor,
                                role=event.role,
                                record_id=event.record_id,
                                note=event.note,
                                before=_jsonable(event.before),
                                after=_jsonable(event.after),
                                payload=_jsonable(dict(event.payload)),
                            )
                        )
            except IntegrityError as err:  # another writer took the same seq first
                raise ConcurrencyConflict(stream_id, current, -1) from err
            return current + len(events)
        except (ConcurrencyConflict, StoreUnavailable):
            raise
        except DBAPIError as err:
            raise StoreUnavailable(str(err.orig)) from err

    def load(self, stream_id: str) -> list[RecordedEvent]:
        rows = self._s.scalars(
            select(HistoryEventRow)
            .where(HistoryEventRow.stream_id == stream_id)
            .order_by(HistoryEventRow.seq)
        )
        return [_to_recorded(r) for r in rows]

    def history(self, record_id: str) -> list[RecordedEvent]:
        mentioned = func.jsonb_path_exists(
            HistoryEventRow.payload, _ANY_DEPTH_EQUALS, func.jsonb_build_object("v", record_id)
        )
        rows = self._s.scalars(
            select(HistoryEventRow)
            .where(or_(HistoryEventRow.record_id == record_id, mentioned))
            .order_by(HistoryEventRow.at, HistoryEventRow.id)
        )
        return [_to_recorded(r) for r in rows]
