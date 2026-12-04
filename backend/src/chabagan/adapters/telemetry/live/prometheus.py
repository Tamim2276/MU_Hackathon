"""MetricsQuery over Prometheus (R7/R9 live path). Series carry `run_id` (set by the fixture exporter).

Row-level request observations do not exist in Prometheus, so `requests()` reports that as a gap and the
failover adapter answers it from the fixture store.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from chabagan.adapters.telemetry.live.http import Backend, BackendError
from chabagan.application.ports.telemetry import QueryResult
from chabagan.domain.telemetry.models import CounterSeries, MetricSample, RequestObservation

STEP_SECONDS = 60


def selector(name: str, run_id: str, labels: dict[str, str] | None) -> str:
    """`name{run_id="…",k="v"}` with values escaped — the PromQL text also shown in evidence links."""
    parts = {"run_id": run_id, **(labels or {})}
    body = ",".join(f'{k}="{_esc(v)}"' for k, v in sorted(parts.items()))
    return f"{name}{{{body}}}"


def _esc(v: str) -> str:
    return str(v).replace("\\", "\\\\").replace('"', '\\"')


def _metric_labels(metric: dict[str, str]) -> tuple[str, dict[str, str]]:
    name = metric.get("__name__", "")
    drop = {"__name__", "run_id", "job", "instance"}
    return name, {k: v for k, v in metric.items() if k not in drop}


class PrometheusMetrics:
    backend_name = "prometheus"

    def __init__(self, backend: Backend) -> None:
        self.backend = backend

    def requests(self, run_id: str, start: datetime, end: datetime) -> QueryResult[RequestObservation]:
        return QueryResult(
            [],
            self.backend_name,
            "(row-level requests are not stored in Prometheus)",
            gaps=["request rows are not available on the live path"],
            degraded=True,
        )

    def window_metrics(
        self, run_id: str, name: str | None = None, labels: dict[str, str] | None = None
    ) -> QueryResult[MetricSample]:
        if not name:
            return QueryResult(
                [], self.backend_name, "", gaps=["a metric name is required on the live path"], degraded=True
            )
        query = selector(name, run_id, labels)
        data = self._query("/api/v1/query", {"query": query})
        now = datetime.now(UTC)
        items = []
        for i, r in enumerate(data.get("result", [])):
            metric_name, metric_labels = _metric_labels(r.get("metric", {}))
            ts, value = r.get("value", [now.timestamp(), "nan"])
            at = datetime.fromtimestamp(float(ts), UTC)
            items.append(
                MetricSample(
                    run_id,
                    f"PROM-{i + 1:04d}",
                    metric_name or name,
                    metric_labels,
                    at - timedelta(seconds=STEP_SECONDS),
                    at,
                    float(value),
                    origin="live",
                )
            )
        return QueryResult(items, self.backend_name, query, gaps=[] if items else [f"no series for {query}"])

    def counters(
        self,
        run_id: str,
        name: str,
        labels: dict[str, str] | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> QueryResult[CounterSeries]:
        end = end or datetime.now(UTC)
        start = start or end - timedelta(hours=72)
        query = selector(name, run_id, labels)
        data = self._query(
            "/api/v1/query_range",
            {
                "query": query,
                "start": start.timestamp(),
                "end": end.timestamp(),
                "step": STEP_SECONDS,
            },
        )
        n = int((end - start).total_seconds() // STEP_SECONDS) + 1
        items = []
        for r in data.get("result", []):
            metric_name, metric_labels = _metric_labels(r.get("metric", {}))
            values: list[float | None] = [None] * n
            for ts, v in r.get("values", []):
                idx = int(round((float(ts) - start.timestamp()) / STEP_SECONDS))
                if 0 <= idx < n:
                    values[idx] = float(v)
            kind = "counter" if (metric_name or name).endswith("_total") else "gauge"
            items.append(
                CounterSeries(run_id, metric_name or name, metric_labels, kind, start, STEP_SECONDS, values)
            )
        gaps = [] if items else [f"no series for {query}"]
        missing = sum(s.missing_points for s in items)
        if missing:
            gaps.append(f"{missing} missing points (scrape gaps) across {len(items)} series")
        return QueryResult(items, self.backend_name, f"{query}[{STEP_SECONDS}s step]", gaps=gaps)

    def _query(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        body = self.backend.get_json(path, params)
        if not isinstance(body, dict) or body.get("status") != "success":
            raise BackendError(f"prometheus: {body.get('error') if isinstance(body, dict) else 'bad body'}")
        return dict(body.get("data") or {})
