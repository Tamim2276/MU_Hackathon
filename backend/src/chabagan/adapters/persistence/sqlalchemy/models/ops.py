"""Platform operations tables (BUILD_PLAN 5.8). Owner: Ariful.

Generic JSON / DateTime types so the same models run on PostgreSQL and on SQLite in tests.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Float, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from chabagan.adapters.persistence.sqlalchemy.base import Base

TS = DateTime(timezone=True)


class HeartbeatRow(Base):
    """Dead-man's switch: each component writes `last_seen` every few seconds."""

    __tablename__ = "heartbeats"
    component: Mapped[str] = mapped_column(String(64), primary_key=True)
    instance_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    last_seen: Mapped[datetime] = mapped_column(TS)
    info: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class AlertRow(Base):
    """One firing episode of one of the three alerts (14B-3), with fire / clear time and evidence."""

    __tablename__ = "alerts"
    __table_args__ = (Index("ix_alerts_name_fired", "name", "fired_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16))  # firing | resolved
    condition: Mapped[str] = mapped_column(String(512))
    window_seconds: Mapped[int] = mapped_column(Integer)
    recovery_condition: Mapped[str] = mapped_column(String(256))
    fired_at: Mapped[datetime] = mapped_column(TS)
    last_true_at: Mapped[datetime] = mapped_column(TS)
    cleared_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class PlatformMinuteRow(Base):
    """Own request count / errors / latency per minute and API instance (R13 own SLO, 14B-2)."""

    __tablename__ = "platform_minutes"
    minute: Mapped[datetime] = mapped_column(TS, primary_key=True)
    instance_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    requests: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    buckets: Mapped[list[int]] = mapped_column(JSON, default=list)
    p95_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
