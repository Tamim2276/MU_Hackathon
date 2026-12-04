"""PostgreSQL ExecutionStore (table executions; idempotency_key is UNIQUE)."""

from __future__ import annotations

import dataclasses

from sqlalchemy import select
from sqlalchemy.orm import Session

from chabagan.adapters.persistence.sqlalchemy.models.decisions import ExecutionRow
from chabagan.domain.remediation.execution import Execution

_FIELDS = [f.name for f in dataclasses.fields(Execution)]


def _from_row(row: ExecutionRow) -> Execution:
    return Execution(**{name: getattr(row, name) for name in _FIELDS})


class SqlExecutionStore:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, execution: Execution) -> None:
        self._s.add(ExecutionRow(**dataclasses.asdict(execution)))
        self._s.flush()

    def save(self, execution: Execution) -> None:
        row = self._s.get(ExecutionRow, execution.id)
        for name, value in dataclasses.asdict(execution).items():
            setattr(row, name, value)
        self._s.flush()

    def get(self, execution_id: str) -> Execution | None:
        row = self._s.get(ExecutionRow, execution_id, populate_existing=True)
        return _from_row(row) if row else None

    def by_key(self, idempotency_key: str) -> Execution | None:
        row = self._s.scalar(select(ExecutionRow).where(ExecutionRow.idempotency_key == idempotency_key))
        return _from_row(row) if row else None

    def for_context(self, context_id: str) -> list[Execution]:
        rows = self._s.scalars(
            select(ExecutionRow).where(ExecutionRow.context_id == context_id).order_by(ExecutionRow.queued_at)
        )
        return [_from_row(r) for r in rows]

    def with_status(self, status: str) -> list[Execution]:
        rows = self._s.scalars(
            select(ExecutionRow).where(ExecutionRow.status == status).order_by(ExecutionRow.queued_at)
        )
        return [_from_row(r) for r in rows]
