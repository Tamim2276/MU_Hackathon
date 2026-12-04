"""Ragib's tables (plan 5.1, 5.4, 5.5): incidents, history events, outbox, idempotency, ids."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from chabagan.adapters.persistence.sqlalchemy.base import Base

TZ = DateTime(timezone=True)
BIGID = BigInteger().with_variant(Integer, "sqlite")  # SQLite only auto-numbers INTEGER primary keys


class IncidentRow(Base):
    """Projection of the incident aggregate; rebuildable from history_events at any time."""

    __tablename__ = "incidents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    service: Mapped[str] = mapped_column(String(128))
    group_key: Mapped[str] = mapped_column(String(256))
    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), index=True)
    severity: Mapped[str] = mapped_column(String(32), default="")
    severity_reason: Mapped[str] = mapped_column(Text, default="")
    impact_severity: Mapped[str | None] = mapped_column(String(32))
    autonomy_override: Mapped[str | None] = mapped_column(String(8))
    attribution_id: Mapped[str | None] = mapped_column(String(32))
    plan_id: Mapped[str | None] = mapped_column(String(32))
    processing_state: Mapped[str] = mapped_column(
        String(32), default="queued"
    )  # queued|running|waiting_human|failed
    ai_status: Mapped[str] = mapped_column(String(32), default="ok")  # ok|degraded|unavailable
    opened_at: Mapped[datetime] = mapped_column(TZ)
    updated_at: Mapped[datetime] = mapped_column(TZ)
    closed_at: Mapped[datetime | None] = mapped_column(TZ)
    budget_consumed: Mapped[Any | None] = mapped_column(JSONB)
    budget_remaining: Mapped[Any | None] = mapped_column(JSONB)
    recurrence_of: Mapped[str | None] = mapped_column(String(32))
    reopen_count: Mapped[int] = mapped_column(Integer, default=0)
    escalation_reasons: Mapped[list] = mapped_column(JSONB, default=list)
    recovery_verified: Mapped[bool] = mapped_column(default=False)
    version: Mapped[int] = mapped_column(Integer)


class HistoryEventRow(Base):
    __tablename__ = "history_events"
    __table_args__ = (
        UniqueConstraint("stream_id", "seq", name="uq_history_stream_seq"),
        Index("ix_history_record_id", "record_id"),
        Index("ix_history_event_type", "event_type"),
        Index("ix_history_at", "at"),
    )

    id: Mapped[int] = mapped_column(BIGID, primary_key=True, autoincrement=True)
    stream_id: Mapped[str] = mapped_column(String(64))
    stream_type: Mapped[str] = mapped_column(String(32))
    seq: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(TZ)
    actor: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(64))
    record_id: Mapped[str] = mapped_column(String(64))
    note: Mapped[str] = mapped_column(Text, default="")
    before: Mapped[Any | None] = mapped_column(JSONB)
    after: Mapped[Any | None] = mapped_column(JSONB)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    correlation_id: Mapped[str | None] = mapped_column(String(64))


class OutboxRow(Base):
    __tablename__ = "outbox"
    __table_args__ = (Index("ix_outbox_ready", "available_at", postgresql_where=text("done_at IS NULL")),)

    id: Mapped[int] = mapped_column(BIGID, primary_key=True, autoincrement=True)
    topic: Mapped[str] = mapped_column(String(64))
    key: Mapped[str] = mapped_column(String(128))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(TZ)
    available_at: Mapped[datetime] = mapped_column(TZ)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_by: Mapped[str | None] = mapped_column(String(128))
    locked_at: Mapped[datetime | None] = mapped_column(TZ)
    done_at: Mapped[datetime | None] = mapped_column(TZ)
    last_error: Mapped[str | None] = mapped_column(Text)


class IdempotencyKeyRow(Base):
    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    scope: Mapped[str] = mapped_column(String(64))
    request_hash: Mapped[str] = mapped_column(String(128))
    response_status: Mapped[int] = mapped_column(Integer)
    response_body: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())


class IdCounterRow(Base):
    """One counter per id prefix (INC, PLAN, ACT, EXE, COR, ...)."""

    __tablename__ = "id_counters"

    prefix: Mapped[str] = mapped_column(String(8), primary_key=True)
    last: Mapped[int] = mapped_column(Integer, default=0)


class DemoUserRow(Base):
    __tablename__ = "demo_users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(32))
    team: Mapped[str] = mapped_column(String(64), default="")


class SystemSettingRow(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
    updated_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())
