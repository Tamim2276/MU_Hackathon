"""Analysis tables (BUILD_PLAN 5.1 config_versions, 5.3 indicator_snapshots / detections)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from chabagan.adapters.persistence.sqlalchemy.base import Base
from chabagan.adapters.persistence.sqlalchemy.models.telemetry import PK, Json

TS = DateTime(timezone=True)


class ConfigVersionRow(Base):
    __tablename__ = "config_versions"
    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(16))
    body: Mapped[dict[str, Any]] = mapped_column(Json)
    source: Mapped[str] = mapped_column(String(16))
    actor: Mapped[str] = mapped_column(String(128))
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TS)


class IndicatorSnapshotRow(Base):
    __tablename__ = "indicator_snapshots"
    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(16))
    service: Mapped[str] = mapped_column(String(128))
    incident_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    kind: Mapped[str] = mapped_column(String(16))
    subject: Mapped[str | None] = mapped_column(String(256), nullable=True)
    as_of: Mapped[datetime] = mapped_column(TS)
    computed_at: Mapped[datetime] = mapped_column(TS)
    config_version_id: Mapped[int | None] = mapped_column(PK, nullable=True)
    path: Mapped[str] = mapped_column(String(16))
    body: Mapped[dict[str, Any]] = mapped_column(Json)  # the full snapshot as served by GET /indicators/{id}
    __table_args__ = (Index("ix_indicator_snapshots_run_service_asof", "run_id", "service", "as_of"),)


class DetectionRow(Base):
    __tablename__ = "detections"
    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(16))
    service: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(32))
    group_key: Mapped[str] = mapped_column(String(512), index=True)
    subject: Mapped[str | None] = mapped_column(String(256), nullable=True)
    as_of: Mapped[datetime] = mapped_column(TS)
    snapshot_id: Mapped[int | None] = mapped_column(PK, nullable=True)
    severity_hint: Mapped[str] = mapped_column(String(16))
    summary: Mapped[str] = mapped_column(Text)
    incident_id: Mapped[str | None] = mapped_column(String(16), nullable=True)


class AttributionRow(Base):
    __tablename__ = "attributions"
    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(String(16), index=True)
    run_id: Mapped[str] = mapped_column(String(16), index=True)
    created_at: Mapped[datetime] = mapped_column(TS)
    body: Mapped[dict[str, Any]] = mapped_column(Json)  # the full attribution as served by GET /evidence


class ImpactRow(Base):
    __tablename__ = "impact_assessments"
    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(String(16), index=True)
    run_id: Mapped[str] = mapped_column(String(16), index=True)
    created_at: Mapped[datetime] = mapped_column(TS)
    body: Mapped[dict[str, Any]] = mapped_column(Json)  # impact + severity decision as recorded
