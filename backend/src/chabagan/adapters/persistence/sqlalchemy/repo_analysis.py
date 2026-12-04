"""SQL analysis stores: config_versions, indicator_snapshots, detections (survive restarts — 14A-4, ET-17)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from chabagan.adapters.persistence.sqlalchemy.models.analysis import (
    AttributionRow,
    ConfigVersionRow,
    DetectionRow,
    ImpactRow,
    IndicatorSnapshotRow,
)
from chabagan.application.ports.analysis import ConfigVersion, DetectionRecord
from chabagan.domain.slo.detection import Detection
from chabagan.domain.slo.snapshot import IndicatorSnapshot


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class _Base:
    def __init__(self, engine: Engine) -> None:
        self._session = sessionmaker(bind=engine, expire_on_commit=False)


class SqlConfigVersions(_Base):
    def add(self, kind: str, body: dict[str, Any], source: str, actor: str, reason: str, at: datetime) -> int:
        with self._session() as s:
            row = ConfigVersionRow(
                kind=kind, body=body, source=source, actor=actor, reason=reason, created_at=at
            )
            s.add(row)
            s.commit()
            return int(row.id)

    def _one(self, row: ConfigVersionRow | None) -> ConfigVersion | None:
        if row is None:
            return None
        return ConfigVersion(
            row.id, row.kind, dict(row.body), row.source, row.actor, row.reason, _utc(row.created_at)
        )

    def latest(self, kind: str) -> ConfigVersion | None:
        with self._session() as s:
            row = (
                s.execute(
                    select(ConfigVersionRow)
                    .where(ConfigVersionRow.kind == kind)
                    .order_by(ConfigVersionRow.id.desc())
                )
                .scalars()
                .first()
            )
            return self._one(row)

    def get(self, version_id: int) -> ConfigVersion | None:
        with self._session() as s:
            return self._one(s.get(ConfigVersionRow, version_id))

    def list(self, kind: str | None = None) -> list[ConfigVersion]:
        q = select(ConfigVersionRow).order_by(ConfigVersionRow.id)
        if kind is not None:
            q = q.where(ConfigVersionRow.kind == kind)
        with self._session() as s:
            return [self._one(r) for r in s.execute(q).scalars()]


class SqlSnapshots(_Base):
    def add(self, snapshot: IndicatorSnapshot, body: dict[str, Any]) -> int:
        with self._session() as s:
            row = IndicatorSnapshotRow(
                run_id=snapshot.run_id,
                service=snapshot.service,
                kind=snapshot.kind,
                subject=snapshot.subject,
                as_of=snapshot.as_of,
                computed_at=datetime.now(UTC),
                config_version_id=snapshot.config_version,
                path=snapshot.path,
                body=body,
            )
            s.add(row)
            s.flush()
            row.body = {**body, "id": int(row.id)}
            s.commit()
            return int(row.id)

    def get(self, snapshot_id: int) -> dict[str, Any] | None:
        with self._session() as s:
            row = s.get(IndicatorSnapshotRow, snapshot_id)
            return dict(row.body) if row else None

    def latest(
        self, run_id: str, service: str, kind: str = "availability", subject: str | None = None
    ) -> dict[str, Any] | None:
        q = select(IndicatorSnapshotRow).where(
            IndicatorSnapshotRow.run_id == run_id,
            IndicatorSnapshotRow.service == service,
            IndicatorSnapshotRow.kind == kind,
        )
        q = q.where(
            IndicatorSnapshotRow.subject.is_(None)
            if subject is None
            else IndicatorSnapshotRow.subject == subject
        )
        q = q.order_by(IndicatorSnapshotRow.as_of.desc(), IndicatorSnapshotRow.id.desc()).limit(1)
        with self._session() as s:
            row = s.execute(q).scalars().first()
            return dict(row.body) if row else None

    def count(self, run_id: str | None = None) -> int:
        q = select(func.count()).select_from(IndicatorSnapshotRow)
        if run_id is not None:
            q = q.where(IndicatorSnapshotRow.run_id == run_id)
        with self._session() as s:
            return int(s.execute(q).scalar_one())


class SqlDetections(_Base):
    def add(self, d: Detection, snapshot_id: int | None, incident_id: str | None) -> int:
        with self._session() as s:
            row = DetectionRow(
                run_id=d.run_id,
                service=d.service,
                kind=d.kind,
                group_key=d.group_key,
                subject=d.subject,
                as_of=d.snapshot.as_of,
                snapshot_id=snapshot_id,
                severity_hint=d.severity_hint,
                summary=d.summary,
                incident_id=incident_id,
            )
            s.add(row)
            s.commit()
            return int(row.id)

    @staticmethod
    def _rec(r: DetectionRow) -> DetectionRecord:
        return DetectionRecord(
            r.id,
            r.run_id,
            r.service,
            r.kind,
            r.group_key,
            r.subject,
            _utc(r.as_of),
            r.snapshot_id,
            r.severity_hint,
            r.summary,
            r.incident_id,
        )

    def by_group(self, group_key: str) -> DetectionRecord | None:
        with self._session() as s:
            row = (
                s.execute(
                    select(DetectionRow).where(DetectionRow.group_key == group_key).order_by(DetectionRow.id)
                )
                .scalars()
                .first()
            )
            return self._rec(row) if row else None

    def list(self, run_id: str | None = None) -> list[DetectionRecord]:
        q = select(DetectionRow).order_by(DetectionRow.id)
        if run_id is not None:
            q = q.where(DetectionRow.run_id == run_id)
        with self._session() as s:
            return [self._rec(r) for r in s.execute(q).scalars()]


class SqlAttributions(_Base):
    @staticmethod
    def _body(r: AttributionRow) -> dict[str, Any]:
        return {**r.body, "id": f"ATT-{r.id:04d}"}

    def add(self, incident_id: str, run_id: str, body: dict[str, Any]) -> str:
        with self._session() as s:
            row = AttributionRow(
                incident_id=incident_id, run_id=run_id, created_at=datetime.now(UTC), body=body
            )
            s.add(row)
            s.commit()
            return f"ATT-{row.id:04d}"

    def get(self, attribution_id: str) -> dict[str, Any] | None:
        try:
            num = int(attribution_id.removeprefix("ATT-"))
        except ValueError:
            return None
        with self._session() as s:
            row = s.get(AttributionRow, num)
            return self._body(row) if row else None

    def latest(self, incident_id: str) -> dict[str, Any] | None:
        with self._session() as s:
            row = (
                s.execute(
                    select(AttributionRow)
                    .where(AttributionRow.incident_id == incident_id)
                    .order_by(AttributionRow.id.desc())
                )
                .scalars()
                .first()
            )
            return self._body(row) if row else None

    def list(self, run_id: str | None = None) -> list[dict[str, Any]]:
        with self._session() as s:
            q = select(AttributionRow).order_by(AttributionRow.id)
            if run_id:
                q = q.where(AttributionRow.run_id == run_id)
            return [self._body(r) for r in s.execute(q).scalars()]


class SqlImpacts(_Base):
    def add(self, incident_id: str, run_id: str, body: dict[str, Any]) -> int:
        with self._session() as s:
            row = ImpactRow(incident_id=incident_id, run_id=run_id, created_at=datetime.now(UTC), body=body)
            s.add(row)
            s.commit()
            return int(row.id)

    def latest(self, incident_id: str) -> dict[str, Any] | None:
        with self._session() as s:
            row = (
                s.execute(
                    select(ImpactRow)
                    .where(ImpactRow.incident_id == incident_id)
                    .order_by(ImpactRow.id.desc())
                )
                .scalars()
                .first()
            )
            return {**row.body, "id": row.id} if row else None

    def list(self, run_id: str | None = None) -> list[dict[str, Any]]:
        with self._session() as s:
            q = select(ImpactRow).order_by(ImpactRow.id)
            if run_id:
                q = q.where(ImpactRow.run_id == run_id)
            return [{**row.body, "id": row.id} for row in s.execute(q).scalars()]
