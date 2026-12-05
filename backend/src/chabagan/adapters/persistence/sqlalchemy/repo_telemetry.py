"""SQL fixture-db: telemetry ports + runs on SQLAlchemy (PostgreSQL in the stack, SQLite in unit tests).

Bulk inserts in batches of 5,000; natural keys dedupe (same file twice adds nothing — ET-11).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, insert, select, tuple_
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from chabagan.adapters.persistence.sqlalchemy.models.telemetry import (
    ChangeEventRow,
    CounterSeriesRow,
    LogLineRow,
    MetricSampleRow,
    RequestObservationRow,
    RunContextRow,
    RunRow,
    TraceSpanRow,
)
from chabagan.application.ports.telemetry import IngestReport, QueryResult
from chabagan.domain.shared.ids import prefixed_id
from chabagan.domain.telemetry.models import (
    CHANGE_SOURCES,
    ChangeEvent,
    CounterSeries,
    LogLine,
    MetricSample,
    Principal,
    RequestObservation,
    Span,
    labels_key,
)
from chabagan.domain.telemetry.run import Run

BACKEND = "fixture-db"
BATCH = 5_000
KEY_LOOKUP = 1_000  # keys checked per duplicate lookup (bounded memory, whatever the table size)


def _utc(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; every stored time is UTC, so naive means UTC here only."""
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _fmt(dt: datetime | None) -> str:
    return dt.isoformat() if dt else "-inf"


def _batches(rows: Sequence[dict[str, Any]]) -> Iterable[Sequence[dict[str, Any]]]:
    for i in range(0, len(rows), BATCH):
        yield rows[i : i + BATCH]


class SqlTelemetryStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._session = sessionmaker(bind=engine, expire_on_commit=False)

    def _s(self) -> Session:
        return self._session()

    # ---------------- write side ----------------
    def _insert_new(
        self, model: type, kind: str, rows: list[dict[str, Any]], key: tuple[str, ...]
    ) -> IngestReport:
        if not rows:
            return IngestReport({kind: 0}, {kind: 0})
        cols = [getattr(model, k) for k in key]
        with self._s() as s:
            # Look up only the keys being written. Loading every key of the run instead grew with the
            # table: a tail run with millions of rows put millions of tuples in memory on every write.
            existing: set[tuple[Any, ...]] = set()
            wanted = list({tuple(r[c] for c in key) for r in rows})
            for i in range(0, len(wanted), KEY_LOOKUP):
                chunk = wanted[i : i + KEY_LOOKUP]
                found = s.execute(select(*cols).where(tuple_(*cols).in_(chunk))).all()
                existing.update(tuple(_norm(v) for v in row) for row in found)
            fresh: list[dict[str, Any]] = []
            for r in rows:
                k = tuple(_norm(r[c]) for c in key)
                if k not in existing:
                    existing.add(k)
                    fresh.append(r)
            for chunk in _batches(fresh):
                s.execute(insert(model), list(chunk))
            s.commit()
        return IngestReport({kind: len(fresh)}, {kind: len(rows) - len(fresh)})

    def write_requests(self, rows: list[RequestObservation]) -> IngestReport:
        data = [
            {
                "run_id": r.run_id,
                "seq": r.seq,
                "ts": r.ts,
                "route": r.route,
                "service": r.service,
                "outcome": r.outcome,
                "attempt_number": r.attempt_number,
                "is_canary": r.is_canary,
                "mesh_rejected": r.mesh_rejected,
                "latency_ms": r.latency_ms,
                "origin": r.origin,
            }
            for r in rows
        ]
        return self._insert_new(RequestObservationRow, "request_observations", data, ("run_id", "seq"))

    def write_metrics(self, rows: list[MetricSample]) -> IngestReport:
        data = [
            {
                "run_id": m.run_id,
                "ref": m.ref,
                "name": m.name,
                "labels": m.labels,
                "labels_key": m.labels_key,
                "window_start": m.window_start,
                "window_end": m.window_end,
                "value": m.value,
                "origin": m.origin,
            }
            for m in rows
        ]
        key = ("run_id", "name", "labels_key", "window_start", "window_end")
        return self._insert_new(MetricSampleRow, "metric_series", data, key)

    def write_counters(self, rows: list[CounterSeries]) -> IngestReport:
        data = [
            {
                "run_id": c.run_id,
                "name": c.name,
                "labels": c.labels,
                "labels_key": c.labels_key,
                "kind": c.kind,
                "start_ts": c.start,
                "step_seconds": c.step_seconds,
                "points": c.values,
            }
            for c in rows
        ]
        return self._insert_new(CounterSeriesRow, "counter_series", data, ("run_id", "name", "labels_key"))

    def write_logs(self, rows: list[LogLine]) -> IngestReport:
        data = [
            {
                "run_id": x.run_id,
                "ref": x.ref,
                "ts": x.ts,
                "service": x.service,
                "level": x.level,
                "message": x.message,
                "trace_id": x.trace_id,
                "request_id": x.request_id,
                "response_flags": x.response_flags,
                "reporter": x.reporter,
                "upstream_cluster": x.upstream_cluster,
                "attributes": x.attributes,
            }
            for x in rows
        ]
        return self._insert_new(LogLineRow, "log_lines", data, ("run_id", "ref"))

    def write_spans(self, rows: list[Span]) -> IngestReport:
        data = [
            {
                "run_id": s.run_id,
                "ref": s.ref,
                "trace_id": s.trace_id,
                "span_id": s.span_id,
                "parent_span_id": s.parent_span_id,
                "service": s.service,
                "kind": s.kind,
                "status": s.status,
                "start_ts": s.start,
                "end_ts": s.end,
                "attributes": s.attributes,
            }
            for s in rows
        ]
        return self._insert_new(TraceSpanRow, "trace_spans", data, ("run_id", "trace_id", "span_id"))

    def write_changes(self, rows: list[ChangeEvent]) -> IngestReport:
        data = [
            {
                "run_id": c.run_id,
                "ref": c.ref,
                "source": c.source,
                "at": c.at,
                "committed_at": c.committed_at,
                "merged_at": c.merged_at,
                "synced_at": c.synced_at,
                "repo": c.repo,
                "path": c.path,
                "object_kind": c.object_kind,
                "object_name": c.object_name,
                "field": c.field,
                "previous_value": c.previous,
                "current_value": c.current,
                "sha": c.sha,
                "author": c.author.id if c.author else None,
                "author_kind": c.author.kind if c.author else None,
                "merged_by": c.merged_by.id if c.merged_by else None,
                "merged_by_kind": c.merged_by.kind if c.merged_by else None,
                "signed": c.signed,
                "squash": c.squash,
                "message": c.message,
                "is_emergency": c.is_emergency,
                "change_record": c.change_record,
                "raw": c.raw,
            }
            for c in rows
        ]
        return self._insert_new(ChangeEventRow, "change_events", data, ("run_id", "ref"))

    def count_requests(self, run_id: str, until: datetime | None = None) -> int:
        q = (
            select(func.count())
            .select_from(RequestObservationRow)
            .where(RequestObservationRow.run_id == run_id)
        )
        if until is not None:
            q = q.where(RequestObservationRow.ts <= until)
        with self._s() as s:
            return int(s.execute(q).scalar_one())

    def last_request(self, run_id: str) -> RequestObservation | None:
        q = (
            select(RequestObservationRow)
            .where(RequestObservationRow.run_id == run_id)
            .order_by(RequestObservationRow.seq.desc())
            .limit(1)
        )
        with self._s() as s:
            row = s.execute(q).scalar_one_or_none()
            return _request(row) if row else None

    # ---------------- read side ----------------
    def requests(self, run_id: str, start: datetime, end: datetime) -> QueryResult[RequestObservation]:
        q = (
            select(RequestObservationRow)
            .where(
                RequestObservationRow.run_id == run_id,
                RequestObservationRow.ts >= start,
                RequestObservationRow.ts <= end,
            )
            .order_by(RequestObservationRow.ts, RequestObservationRow.seq)
        )
        with self._s() as s:
            items = [_request(r) for r in s.execute(q).scalars()]
        text = (
            f"SELECT * FROM request_observations WHERE run_id='{run_id}' "
            f"AND ts BETWEEN '{_fmt(start)}' AND '{_fmt(end)}' ORDER BY ts, seq"
        )
        return QueryResult(items, BACKEND, text)

    def window_metrics(
        self, run_id: str, name: str | None = None, labels: dict[str, str] | None = None
    ) -> QueryResult[MetricSample]:
        q = select(MetricSampleRow).where(MetricSampleRow.run_id == run_id)
        if name is not None:
            q = q.where(MetricSampleRow.name == name)
        with self._s() as s:
            rows = list(s.execute(q.order_by(MetricSampleRow.window_start, MetricSampleRow.ref)).scalars())
        items = [_metric(r) for r in rows if all(r.labels.get(k) == v for k, v in (labels or {}).items())]
        sel = ", ".join(f'{k}="{v}"' for k, v in (labels or {}).items())
        metric = name or "{__name__=~'.+'}"
        return QueryResult(items, BACKEND, f"{metric}{{{sel}}} (run {run_id})")

    def counters(
        self,
        run_id: str,
        name: str,
        labels: dict[str, str] | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> QueryResult[CounterSeries]:
        q = select(CounterSeriesRow).where(CounterSeriesRow.run_id == run_id, CounterSeriesRow.name == name)
        with self._s() as s:
            rows = list(s.execute(q).scalars())
        items = [_counter(r) for r in rows if all(r.labels.get(k) == v for k, v in (labels or {}).items())]
        sel = ", ".join(f'{k}="{v}"' for k, v in (labels or {}).items())
        gaps = [
            f"{c.name}{{{c.labels_key}}}: {c.missing_points} missing point(s)"
            for c in items
            if c.missing_points
        ]
        return QueryResult(items, BACKEND, f"{name}{{{sel}}}[{_fmt(start)}, {_fmt(end)}]", gaps=gaps)

    def logs(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        service: str | None = None,
        trace_id: str | None = None,
        contains: str | None = None,
    ) -> QueryResult[LogLine]:
        q = select(LogLineRow).where(
            LogLineRow.run_id == run_id, LogLineRow.ts >= start, LogLineRow.ts <= end
        )
        if service is not None:
            q = q.where(LogLineRow.service == service)
        if trace_id is not None:
            q = q.where(LogLineRow.trace_id == trace_id)
        with self._s() as s:
            items = [_log(r) for r in s.execute(q.order_by(LogLineRow.ts, LogLineRow.ref)).scalars()]
        if contains is not None:
            items = [x for x in items if contains.lower() in x.message.lower()]
        sel = f'service="{service}"' if service else f'run_id="{run_id}"'
        text = "{" + sel + "}" + (f' |= "{contains}"' if contains else "")
        text += f' | trace_id="{trace_id}"' if trace_id else ""
        return QueryResult(items, BACKEND, text)

    def spans(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        trace_id: str | None = None,
        service: str | None = None,
        errors_only: bool = False,
    ) -> QueryResult[Span]:
        q = select(TraceSpanRow).where(TraceSpanRow.run_id == run_id)
        if trace_id is not None:
            q = q.where(TraceSpanRow.trace_id == trace_id)
        if service is not None:
            q = q.where(TraceSpanRow.service == service)
        if errors_only:
            q = q.where(TraceSpanRow.status == "ERROR")
        with self._s() as s:
            rows = list(s.execute(q.order_by(TraceSpanRow.ref)).scalars())
        items = [_span(r) for r in rows]
        items = [x for x in items if x.start is None or start <= x.start <= end]
        parts = [f'trace:id = "{trace_id}"'] if trace_id else []
        parts += [f'resource.service.name = "{service}"'] if service else []
        parts += ["status = error"] if errors_only else []
        return QueryResult(
            items,
            BACKEND,
            "{ " + (" && ".join(parts) or "true") + " }",
            gaps=[] if items else ["no trace spans in window"],
        )

    def changes(
        self, run_id: str, start: datetime, end: datetime, *, sources: frozenset[str] | None = None
    ) -> QueryResult[ChangeEvent]:
        q = select(ChangeEventRow).where(
            ChangeEventRow.run_id == run_id, ChangeEventRow.at >= start, ChangeEventRow.at <= end
        )
        if sources is not None:
            q = q.where(ChangeEventRow.source.in_(sources))
        with self._s() as s:
            items = [
                _change(r) for r in s.execute(q.order_by(ChangeEventRow.at, ChangeEventRow.ref)).scalars()
            ]
        src = ",".join(sorted(sources)) if sources else "all"
        return QueryResult(
            items, BACKEND, f"changes(run={run_id}, sources={src}, from={_fmt(start)}, to={_fmt(end)})"
        )

    def sources(self) -> list[str]:
        return list(CHANGE_SOURCES)

    # ---------------- runs ----------------
    def next_id(self) -> str:
        with self._s() as s:
            ids = s.execute(select(RunRow.id)).scalars().all()
        numbers = [int(i.split("-")[1]) for i in ids if i.startswith("RUN-")]
        return prefixed_id("RUN", max(numbers, default=0) + 1)

    def add(self, run: Run, context: dict[str, Any], emergency_pattern: str | None) -> None:
        with self._s() as s:
            s.add(RunRow(**_run_fields(run)))
            s.add(RunContextRow(run_id=run.id, context=context, emergency_pattern=emergency_pattern))
            s.commit()

    def get(self, run_id: str) -> Run | None:
        with self._s() as s:
            row = s.get(RunRow, run_id)
            return _run(row) if row else None

    def save(self, run: Run) -> None:
        with self._s() as s:
            row = s.get(RunRow, run.id)
            if row is None:
                raise KeyError(run.id)
            for k, v in _run_fields(run).items():
                setattr(row, k, v)
            s.commit()

    def list(self) -> list[Run]:
        with self._s() as s:
            return [_run(r) for r in s.execute(select(RunRow).order_by(RunRow.id)).scalars()]

    def context(self, run_id: str) -> dict[str, Any]:
        with self._s() as s:
            row = s.get(RunContextRow, run_id)
        if row is None:
            raise KeyError(f"unknown run {run_id}")
        return dict(row.context)


# ---------------- row <-> domain ----------------
def _norm(v: Any) -> Any:
    return _utc(v) if isinstance(v, datetime) else v


def _request(r: RequestObservationRow) -> RequestObservation:
    return RequestObservation(
        run_id=r.run_id,
        seq=r.seq,
        ts=_utc(r.ts),
        route=r.route,
        service=r.service,
        outcome=r.outcome,
        attempt_number=r.attempt_number,
        is_canary=r.is_canary,
        mesh_rejected=r.mesh_rejected,
        latency_ms=r.latency_ms,
        origin=r.origin,
    )


def _metric(r: MetricSampleRow) -> MetricSample:
    return MetricSample(
        run_id=r.run_id,
        ref=r.ref,
        name=r.name,
        labels=dict(r.labels),
        window_start=_utc(r.window_start),
        window_end=_utc(r.window_end),
        value=r.value,
        origin=r.origin,
    )


def _counter(r: CounterSeriesRow) -> CounterSeries:
    return CounterSeries(
        run_id=r.run_id,
        name=r.name,
        labels=dict(r.labels),
        kind=r.kind,
        start=_utc(r.start_ts),
        step_seconds=r.step_seconds,
        values=list(r.points),
    )


def _log(r: LogLineRow) -> LogLine:
    return LogLine(
        run_id=r.run_id,
        ref=r.ref,
        ts=_utc(r.ts),
        service=r.service,
        level=r.level,
        message=r.message,
        trace_id=r.trace_id,
        request_id=r.request_id,
        response_flags=r.response_flags,
        reporter=r.reporter,
        upstream_cluster=r.upstream_cluster,
        attributes=dict(r.attributes or {}),
    )


def _span(r: TraceSpanRow) -> Span:
    return Span(
        run_id=r.run_id,
        ref=r.ref,
        trace_id=r.trace_id,
        span_id=r.span_id,
        parent_span_id=r.parent_span_id,
        service=r.service,
        kind=r.kind,
        status=r.status,
        start=_utc(r.start_ts),
        end=_utc(r.end_ts),
        attributes=dict(r.attributes or {}),
    )


def _principal(pid: str | None, kind: str | None) -> Principal | None:
    return Principal(pid, kind or "unknown") if pid else None


def _change(r: ChangeEventRow) -> ChangeEvent:
    return ChangeEvent(
        run_id=r.run_id,
        ref=r.ref,
        source=r.source,
        at=_utc(r.at),
        repo=r.repo,
        path=r.path,
        object_kind=r.object_kind,
        object_name=r.object_name,
        field=r.field,
        previous=r.previous_value,
        current=r.current_value,
        sha=r.sha,
        author=_principal(r.author, r.author_kind),
        merged_by=_principal(r.merged_by, r.merged_by_kind),
        signed=r.signed,
        squash=r.squash,
        message=r.message,
        is_emergency=r.is_emergency,
        change_record=r.change_record,
        committed_at=_utc(r.committed_at),
        merged_at=_utc(r.merged_at),
        synced_at=_utc(r.synced_at),
        raw=dict(r.raw or {}),
    )


def _run_fields(run: Run) -> dict[str, Any]:
    return {
        "id": run.id,
        "scenario": run.scenario,
        "kind": run.kind,
        "reading": run.reading,
        "fixture_path": run.fixture_path,
        "seed": run.seed,
        "status": run.status,
        "window_start": run.window_start,
        "window_end": run.window_end,
        "clock_at": run.clock_at,
        "speed": run.speed,
        "created_by": run.created_by,
        "created_at": run.created_at,
        "notes": run.notes,
    }


def _run(r: RunRow) -> Run:
    return Run(
        id=r.id,
        scenario=r.scenario,
        kind=r.kind,
        reading=r.reading,
        fixture_path=r.fixture_path,
        seed=r.seed,
        status=r.status,
        window_start=_utc(r.window_start),
        window_end=_utc(r.window_end),
        clock_at=_utc(r.clock_at),
        speed=r.speed,
        created_by=r.created_by,
        created_at=_utc(r.created_at),
        notes=dict(r.notes or {}),
    )


__all__ = ["SqlTelemetryStore", "labels_key"]
