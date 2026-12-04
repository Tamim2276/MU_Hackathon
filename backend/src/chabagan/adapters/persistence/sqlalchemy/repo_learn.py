"""SQL corrections store (R14, Y10) on the `corrections` table (plan 6.2)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from chabagan.adapters.persistence.sqlalchemy.models.decisions import CorrectionRow
from chabagan.domain.learn.corrections import Correction


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class SqlCorrections:
    def __init__(self, engine: Engine) -> None:
        self._session = sessionmaker(bind=engine, expire_on_commit=False)

    def add(self, correction: Correction) -> str:
        with self._session() as s:
            n = int(s.scalar(select(func.count()).select_from(CorrectionRow)) or 0)
            cid = f"COR-{n + 1:04d}"
            s.add(
                CorrectionRow(
                    id=cid,
                    incident_id=correction.incident_id,
                    target_kind=correction.target_kind,
                    before={"intent": correction.before} if correction.before else None,
                    after={"intent": correction.intent},
                    pattern=correction.pattern,
                    actor=correction.actor,
                    role=correction.role,
                    rationale=correction.rationale,
                    active=correction.active,
                    created_at=correction.created_at,
                )
            )
            s.commit()
            return cid

    def list(self) -> list[Correction]:
        with self._session() as s:
            rows = s.scalars(select(CorrectionRow).order_by(CorrectionRow.created_at, CorrectionRow.id)).all()
            return [
                Correction(
                    id=r.id,
                    incident_id=r.incident_id,
                    target_kind=r.target_kind,
                    pattern=r.pattern or "",
                    intent=str((r.after or {}).get("intent", "unclear")),
                    actor=r.actor,
                    role=r.role,
                    rationale=r.rationale,
                    created_at=_utc(r.created_at),
                    active=r.active,
                    before=(r.before or {}).get("intent"),
                )
                for r in rows
            ]
