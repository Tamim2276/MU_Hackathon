"""PostgreSQL WorldState + applied keys; each call is its own short transaction."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import sessionmaker

from chabagan.adapters.persistence.sqlalchemy.models.world import WorldAppliedKeyRow, WorldObjectRow


class SqlWorldState:
    def __init__(self, session_factory: sessionmaker) -> None:
        self._sessions = session_factory

    def _upsert(self, run_id: str, target: str, field: str, value: str, by: str) -> None:
        with self._sessions.begin() as s:
            s.execute(
                insert(WorldObjectRow)
                .values(run_id=run_id, target=target, field=field, value=value, updated_by=by)
                .on_conflict_do_update(
                    index_elements=["run_id", "target", "field"], set_={"value": value, "updated_by": by}
                )
            )

    def seed(self, run_id: str, objects: list[tuple[str, str, str]]) -> None:
        for target, field, value in objects:
            self._upsert(run_id, target, field, value, "seed")

    def read(self, run_id: str, target: str, field: str) -> str | None:
        with self._sessions() as s:
            row = s.get(WorldObjectRow, (run_id, target, field))
            return row.value if row else None

    def snapshot(self, run_id: str) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        with self._sessions() as s:
            for row in s.scalars(select(WorldObjectRow).where(WorldObjectRow.run_id == run_id)):
                out.setdefault(row.target, {})[row.field] = row.value
        return out

    def write(self, run_id: str, target: str, field: str, value: str) -> None:
        self._upsert(run_id, target, field, value, "remediation")

    def applied(self, key: str) -> tuple[str | None, str] | None:
        with self._sessions() as s:
            row = s.get(WorldAppliedKeyRow, key)
            return (row.before, row.after) if row else None

    def record_applied(
        self, key: str, run_id: str, target: str, field: str, before: str | None, after: str
    ) -> bool:
        """True if this call recorded the key (first apply); False if it was already there."""
        with self._sessions.begin() as s:
            got = s.execute(
                insert(WorldAppliedKeyRow)
                .values(
                    idempotency_key=key, run_id=run_id, target=target, field=field, before=before, after=after
                )
                .on_conflict_do_nothing(index_elements=["idempotency_key"])
                .returning(WorldAppliedKeyRow.idempotency_key)
            ).first()
        return got is not None
