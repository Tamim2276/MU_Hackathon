"""In-memory fixture-db: every telemetry port + runs, for unit tests and single-process demos.

Same behaviour as the SQL repository: natural-key dedupe, inclusive time windows, query text on every result.
"""

from __future__ import annotations

import bisect
import threading
from datetime import datetime
from typing import Any

from chabagan.application.ports.telemetry import IngestReport, QueryResult
from chabagan.domain.shared.ids import prefixed_id
from chabagan.domain.telemetry.models import (
    CHANGE_SOURCES,
    ChangeEvent,
    CounterSeries,
    LogLine,
    MetricSample,
    RequestObservation,
    Span,
)
from chabagan.domain.telemetry.run import Run

BACKEND = "fixture-db"


def _fmt(dt: datetime | None) -> str:
    return dt.isoformat() if dt else "-inf"


def _labels_match(have: dict[str, str], want: dict[str, str] | None) -> bool:
    return all(have.get(k) == v for k, v in (want or {}).items())


def _report(kind: str, inserted: int, duplicates: int) -> IngestReport:
    return IngestReport(inserted={kind: inserted}, duplicates={kind: duplicates})


class InMemoryTelemetryStore:
    """Implements MetricsQuery, LogQuery, TraceQuery, ChangeEventQuery, TelemetryWriter and RunRepository."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._requests: dict[str, dict[int, RequestObservation]] = {}
        self._req_index: dict[str, list[tuple[datetime, int]]] = {}
        self._metrics: dict[tuple, MetricSample] = {}
        self._counters: dict[tuple, CounterSeries] = {}
        self._logs: dict[tuple, LogLine] = {}
        self._spans: dict[tuple, Span] = {}
        self._changes: dict[tuple, ChangeEvent] = {}
        self._runs: dict[str, Run] = {}
        self._context: dict[str, dict[str, Any]] = {}
        self._run_seq = 0

    # ---------------- write side ----------------
    def write_requests(self, rows: list[RequestObservation]) -> IngestReport:
        new = dup = 0
        with self._lock:
            for r in rows:
                bucket = self._requests.setdefault(r.run_id, {})
                if r.seq in bucket:
                    dup += 1
                    continue
                bucket[r.seq] = r
                bisect.insort(self._req_index.setdefault(r.run_id, []), (r.ts, r.seq))
                new += 1
        return _report("request_observations", new, dup)

    def _put(self, table: dict, key: tuple, row: Any) -> bool:
        if key in table:
            return False
        table[key] = row
        return True

    def write_metrics(self, rows: list[MetricSample]) -> IngestReport:
        with self._lock:
            new = sum(
                self._put(self._metrics, (m.run_id, m.name, m.labels_key, m.window_start, m.window_end), m)
                for m in rows
            )
        return _report("metric_series", new, len(rows) - new)

    def write_counters(self, rows: list[CounterSeries]) -> IngestReport:
        with self._lock:
            new = sum(self._put(self._counters, (c.run_id, c.name, c.labels_key), c) for c in rows)
        return _report("counter_series", new, len(rows) - new)

    def write_logs(self, rows: list[LogLine]) -> IngestReport:
        with self._lock:
            new = sum(self._put(self._logs, (x.run_id, x.ref), x) for x in rows)
        return _report("log_lines", new, len(rows) - new)

    def write_spans(self, rows: list[Span]) -> IngestReport:
        with self._lock:
            new = sum(self._put(self._spans, (s.run_id, s.trace_id, s.span_id), s) for s in rows)
        return _report("trace_spans", new, len(rows) - new)

    def write_changes(self, rows: list[ChangeEvent]) -> IngestReport:
        with self._lock:
            new = sum(self._put(self._changes, (c.run_id, c.ref), c) for c in rows)
        return _report("change_events", new, len(rows) - new)

    def count_requests(self, run_id: str, until: datetime | None = None) -> int:
        index = self._req_index.get(run_id, [])
        if until is None:
            return len(index)
        return bisect.bisect_right(index, (until, float("inf")))

    def last_request(self, run_id: str) -> RequestObservation | None:
        index = self._req_index.get(run_id)
        if not index:
            return None
        seq = max(self._requests[run_id])
        return self._requests[run_id][seq]

    # ---------------- read side ----------------
    def requests(self, run_id: str, start: datetime, end: datetime) -> QueryResult[RequestObservation]:
        index = self._req_index.get(run_id, [])
        lo = bisect.bisect_left(index, (start, -1))
        hi = bisect.bisect_right(index, (end, float("inf")))
        rows = self._requests.get(run_id, {})
        items = [rows[seq] for _, seq in index[lo:hi]]
        return QueryResult(
            items,
            BACKEND,
            f"SELECT * FROM request_observations WHERE run_id='{run_id}' "
            f"AND ts BETWEEN '{_fmt(start)}' AND '{_fmt(end)}' ORDER BY ts, seq",
        )

    def window_metrics(
        self, run_id: str, name: str | None = None, labels: dict[str, str] | None = None
    ) -> QueryResult[MetricSample]:
        items = [
            m
            for (rid, *_), m in self._metrics.items()
            if rid == run_id and (name is None or m.name == name) and _labels_match(m.labels, labels)
        ]
        items.sort(key=lambda m: (m.window_start, m.ref))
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
        items = [
            c
            for (rid, n, _), c in self._counters.items()
            if rid == run_id and n == name and _labels_match(c.labels, labels)
        ]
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
        items = [
            x
            for (rid, _), x in self._logs.items()
            if rid == run_id
            and x.ts is not None
            and start <= x.ts <= end
            and (service is None or x.service == service)
            and (trace_id is None or x.trace_id == trace_id)
            and (contains is None or contains.lower() in x.message.lower())
        ]
        items.sort(key=lambda x: (x.ts, x.ref))
        sel = f'service="{service}"' if service else f'run_id="{run_id}"'
        q = (
            "{"
            + sel
            + "}"
            + (f' |= "{contains}"' if contains else "")
            + (f' | trace_id="{trace_id}"' if trace_id else "")
        )
        return QueryResult(items, BACKEND, q)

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
        items = [
            s
            for (rid, *_), s in self._spans.items()
            if rid == run_id
            # fixture spans without timestamps belong to the window they were shipped with
            and (s.start is None or start <= s.start <= end)
            and (trace_id is None or s.trace_id == trace_id)
            and (service is None or s.service == service)
            and (not errors_only or s.status == "ERROR")
        ]
        items.sort(key=lambda s: s.ref)
        parts = [f'trace:id = "{trace_id}"'] if trace_id else []
        parts += [f'resource.service.name = "{service}"'] if service else []
        parts += ["status = error"] if errors_only else []
        q = "{ " + (" && ".join(parts) or "true") + " }"
        gaps = [] if items else ["no trace spans in window"]
        return QueryResult(items, BACKEND, q, gaps=gaps)

    def changes(
        self, run_id: str, start: datetime, end: datetime, *, sources: frozenset[str] | None = None
    ) -> QueryResult[ChangeEvent]:
        items = [
            c
            for (rid, _), c in self._changes.items()
            if rid == run_id and start <= c.at <= end and (sources is None or c.source in sources)
        ]
        items.sort(key=lambda c: (c.at, c.ref))
        src = ",".join(sorted(sources)) if sources else "all"
        return QueryResult(
            items, BACKEND, f"changes(run={run_id}, sources={src}, from={_fmt(start)}, to={_fmt(end)})"
        )

    def sources(self) -> list[str]:
        return list(CHANGE_SOURCES)

    # ---------------- runs ----------------
    def next_id(self) -> str:
        with self._lock:
            self._run_seq += 1
            return prefixed_id("RUN", self._run_seq)

    def add(self, run: Run, context: dict[str, Any], emergency_pattern: str | None) -> None:
        with self._lock:
            if run.id in self._runs:
                raise ValueError(f"run {run.id} exists")
            self._runs[run.id] = run
            self._context[run.id] = dict(context)

    def get(self, run_id: str) -> Run | None:
        return self._runs.get(run_id)

    def save(self, run: Run) -> None:
        with self._lock:
            if run.id not in self._runs:
                raise KeyError(run.id)
            self._runs[run.id] = run

    def list(self) -> list[Run]:
        return sorted(self._runs.values(), key=lambda r: r.id)

    def context(self, run_id: str) -> dict[str, Any]:
        if run_id not in self._context:
            raise KeyError(f"unknown run {run_id}")
        return self._context[run_id]
