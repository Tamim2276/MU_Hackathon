"""PostgreSQL GuardrailLog; each call is its own short transaction."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import sessionmaker

from chabagan.adapters.persistence.sqlalchemy.models.agent import (
    GuardrailScanRow,
    GuardrailViolationRow,
    InjectionFlagRow,
)

VIOLATION_FIELDS = ("agent_run_id", "incident_id", "layer", "guard", "detail", "raw_excerpt", "source")
INJECTION_FIELDS = ("run_id", "incident_id", "source_kind", "source_ref", "excerpt", "patterns")


def _row(obj: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    out = {"id": obj.id, **{f: getattr(obj, f) for f in fields}}
    out["created_at"] = obj.created_at.isoformat() if obj.created_at else None
    return out


class SqlGuardrailLog:
    def __init__(self, session_factory: sessionmaker) -> None:
        self._sessions = session_factory

    def record_violation(self, row: dict[str, Any]) -> int:
        with self._sessions.begin() as s:
            obj = GuardrailViolationRow(**{f: row.get(f) for f in VIOLATION_FIELDS if f in row})
            s.add(obj)
            s.flush()
            return int(obj.id)

    def record_injection(self, row: dict[str, Any]) -> int:
        with self._sessions.begin() as s:
            obj = InjectionFlagRow(**{f: row.get(f) for f in INJECTION_FIELDS if f in row})
            s.add(obj)
            s.flush()
            return int(obj.id)

    def violations(self, incident_id: str | None = None) -> list[dict[str, Any]]:
        q = select(GuardrailViolationRow).order_by(GuardrailViolationRow.id)
        if incident_id is not None:
            q = q.where(GuardrailViolationRow.incident_id == incident_id)
        with self._sessions() as s:
            return [_row(r, VIOLATION_FIELDS) for r in s.scalars(q)]

    def injections(self, run_id: str | None = None, incident_id: str | None = None) -> list[dict[str, Any]]:
        q = select(InjectionFlagRow).order_by(InjectionFlagRow.id)
        if run_id is not None:
            q = q.where(InjectionFlagRow.run_id == run_id)
        if incident_id is not None:
            q = q.where(InjectionFlagRow.incident_id == incident_id)
        with self._sessions() as s:
            return [_row(r, INJECTION_FIELDS) for r in s.scalars(q)]

    def mark_scanned(self, run_id: str) -> None:
        with self._sessions.begin() as s:
            s.execute(insert(GuardrailScanRow).values(run_id=run_id).on_conflict_do_nothing())

    def scanned(self, run_id: str) -> bool:
        with self._sessions() as s:
            return s.get(GuardrailScanRow, run_id) is not None
