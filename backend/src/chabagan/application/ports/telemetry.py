"""Telemetry ports (BUILD_PLAN 4.6) — read side used by analysis, write side used by Collect (ingest + tail).

Adapters: fixture-db (memory + SQL) [Yeaser]; Prometheus / Loki / Tempo [Ariful].
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Generic, Protocol, TypeVar

from chabagan.domain.telemetry.models import (
    ChangeEvent,
    CounterSeries,
    LogLine,
    MetricSample,
    RequestObservation,
    Span,
)
from chabagan.domain.telemetry.run import Run

T = TypeVar("T")


@dataclass(frozen=True)
class QueryResult(Generic[T]):
    items: list[T]
    backend: str  # "fixture-db" | "prometheus" | "loki" | "tempo"
    query: str  # human-readable query text shown in evidence links
    gaps: list[str] = field(default_factory=list)
    degraded: bool = False


class MetricsQuery(Protocol):
    def requests(self, run_id: str, start: datetime, end: datetime) -> QueryResult[RequestObservation]: ...

    def window_metrics(
        self, run_id: str, name: str | None = None, labels: dict[str, str] | None = None
    ) -> QueryResult[MetricSample]: ...

    def counters(
        self,
        run_id: str,
        name: str,
        labels: dict[str, str] | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> QueryResult[CounterSeries]: ...


class LogQuery(Protocol):
    def logs(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        service: str | None = None,
        trace_id: str | None = None,
        contains: str | None = None,
    ) -> QueryResult[LogLine]: ...


class TraceQuery(Protocol):
    def spans(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        trace_id: str | None = None,
        service: str | None = None,
        errors_only: bool = False,
    ) -> QueryResult[Span]: ...


class ChangeEventQuery(Protocol):
    def changes(
        self, run_id: str, start: datetime, end: datetime, *, sources: frozenset[str] | None = None
    ) -> QueryResult[ChangeEvent]: ...

    def sources(self) -> list[str]: ...


@dataclass(frozen=True)
class IngestReport:
    """What one write did: inserted rows per kind and rows skipped as duplicates (natural keys)."""

    inserted: dict[str, int]
    duplicates: dict[str, int]


class TelemetryWriter(Protocol):
    """Write side. Every method dedupes on the natural key, so writing the same file twice adds nothing."""

    def write_requests(self, rows: list[RequestObservation]) -> IngestReport: ...

    def write_metrics(self, rows: list[MetricSample]) -> IngestReport: ...

    def write_counters(self, rows: list[CounterSeries]) -> IngestReport: ...

    def write_logs(self, rows: list[LogLine]) -> IngestReport: ...

    def write_spans(self, rows: list[Span]) -> IngestReport: ...

    def write_changes(self, rows: list[ChangeEvent]) -> IngestReport: ...

    def count_requests(self, run_id: str, until: datetime | None = None) -> int: ...

    def last_request(self, run_id: str) -> RequestObservation | None: ...


class RunRepository(Protocol):
    def next_id(self) -> str: ...

    def add(self, run: Run, context: dict[str, Any], emergency_pattern: str | None) -> None: ...

    def get(self, run_id: str) -> Run | None: ...

    def save(self, run: Run) -> None: ...

    def list(self) -> list[Run]: ...

    def context(self, run_id: str) -> dict[str, Any]: ...
