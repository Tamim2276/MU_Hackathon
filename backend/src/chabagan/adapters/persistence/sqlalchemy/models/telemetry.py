"""Runs and telemetry store tables (BUILD_PLAN 5.2).

Timestamps are timestamptz in UTC; JSON is jsonb on PostgreSQL.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from chabagan.adapters.persistence.sqlalchemy.base import Base

Json = JSON().with_variant(JSONB(), "postgresql")
TS = DateTime(timezone=True)
# SQLite only auto-increments INTEGER PRIMARY KEY; PostgreSQL gets BIGINT.
PK = BigInteger().with_variant(Integer(), "sqlite")


class RunRow(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    scenario: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16))
    reading: Mapped[str] = mapped_column(String(16))
    fixture_path: Mapped[str] = mapped_column(Text)
    seed: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(16))
    window_start: Mapped[datetime] = mapped_column(TS)
    window_end: Mapped[datetime] = mapped_column(TS)
    clock_at: Mapped[datetime] = mapped_column(TS)
    speed: Mapped[float] = mapped_column(Float)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(TS)
    notes: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)


class RunContextRow(Base):
    __tablename__ = "run_context"
    run_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    context: Mapped[dict[str, Any]] = mapped_column(Json)
    emergency_pattern: Mapped[str | None] = mapped_column(Text, nullable=True)


class RequestObservationRow(Base):
    __tablename__ = "request_observations"
    run_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(TS)
    route: Mapped[str] = mapped_column(String(256))
    service: Mapped[str] = mapped_column(String(128))
    outcome: Mapped[str] = mapped_column(String(16))
    attempt_number: Mapped[int] = mapped_column(Integer)
    is_canary: Mapped[bool] = mapped_column(Boolean)
    mesh_rejected: Mapped[bool] = mapped_column(Boolean)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    origin: Mapped[str] = mapped_column(String(16), default="fixture")
    __table_args__ = (Index("ix_request_observations_run_ts", "run_id", "ts"),)


class MetricSampleRow(Base):
    __tablename__ = "metric_samples"
    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(256))
    labels: Mapped[dict[str, str]] = mapped_column(Json)
    labels_key: Mapped[str] = mapped_column(Text)
    window_start: Mapped[datetime] = mapped_column(TS)
    window_end: Mapped[datetime] = mapped_column(TS)
    value: Mapped[float] = mapped_column(Float)
    origin: Mapped[str] = mapped_column(String(16), default="fixture")
    __table_args__ = (
        UniqueConstraint(
            "run_id", "name", "labels_key", "window_start", "window_end", name="uq_metric_samples"
        ),
        Index("ix_metric_samples_run_ref", "run_id", "ref"),
    )


class CounterSeriesRow(Base):
    __tablename__ = "counter_series"
    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(256))
    labels: Mapped[dict[str, str]] = mapped_column(Json)
    labels_key: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))
    start_ts: Mapped[datetime] = mapped_column(TS)
    step_seconds: Mapped[int] = mapped_column(Integer)
    points: Mapped[list[float | None]] = mapped_column(Json)  # nulls kept: a null is a scrape gap
    __table_args__ = (UniqueConstraint("run_id", "name", "labels_key", name="uq_counter_series"),)


class LogLineRow(Base):
    __tablename__ = "log_lines"
    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str] = mapped_column(String(64))
    ts: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    service: Mapped[str | None] = mapped_column(String(128), nullable=True)
    level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    message: Mapped[str] = mapped_column(Text)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    response_flags: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reporter: Mapped[str | None] = mapped_column(String(32), nullable=True)
    upstream_cluster: Mapped[str | None] = mapped_column(Text, nullable=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    injection_suspected: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        UniqueConstraint("run_id", "ref", name="uq_log_lines"),
        Index("ix_log_lines_run_trace", "run_id", "trace_id"),
    )


class TraceSpanRow(Base):
    __tablename__ = "trace_spans"
    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str] = mapped_column(String(64))
    trace_id: Mapped[str] = mapped_column(String(64))
    span_id: Mapped[str] = mapped_column(String(64))
    parent_span_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    service: Mapped[str | None] = mapped_column(String(128), nullable=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    start_ts: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    end_ts: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    __table_args__ = (
        UniqueConstraint("run_id", "trace_id", "span_id", name="uq_trace_spans"),
        Index("ix_trace_spans_run_trace", "run_id", "trace_id"),
    )


class ChangeEventRow(Base):
    __tablename__ = "change_events"
    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(16))
    at: Mapped[datetime] = mapped_column(TS)
    committed_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    merged_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    repo: Mapped[str | None] = mapped_column(Text, nullable=True)
    path: Mapped[str | None] = mapped_column(Text, nullable=True)
    object_kind: Mapped[str | None] = mapped_column(String(64), nullable=True)
    object_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    field: Mapped[str | None] = mapped_column(Text, nullable=True)
    previous_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    author: Mapped[str | None] = mapped_column(String(256), nullable=True)
    author_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    merged_by: Mapped[str | None] = mapped_column(String(256), nullable=True)
    merged_by_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    signed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    squash: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_emergency: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    change_record: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    injection_suspected: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        UniqueConstraint("run_id", "ref", name="uq_change_events"),
        Index("ix_change_events_run_at", "run_id", "at"),
        Index("ix_change_events_run_object", "run_id", "object_name"),
    )
