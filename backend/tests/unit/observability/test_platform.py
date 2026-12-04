"""A8 — own metrics (/metrics), request stats, own SLO and the platform tiles (ET-103)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from chabagan.adapters.observability.ops_service import OpsConfig, OpsService
from chabagan.adapters.observability.prom import PromTelemetry
from chabagan.adapters.observability.requests import MinuteStats, RequestStats, own_slo, percentile_ms
from chabagan.entrypoints.api.routers import metrics as metrics_router
from chabagan.entrypoints.wiring import Container

from .fake_ops_repo import FakeOpsRepo

NOW = datetime(2026, 12, 5, 1, 0, 30, tzinfo=UTC)


def test_prom_adapter_records_spans_counters_and_histograms() -> None:
    t = PromTelemetry()
    with t.span("stage.observe", incident_id="INC-1"):
        pass
    t.count("actions", status="applied")
    t.observe("tokens", 120.0, model="rules")
    text = t.render().decode()
    assert 'chabagan_span_seconds_count{span="stage.observe"} 1.0' in text
    assert 'chabagan_spans_total{span="stage.observe",status="ok"} 1.0' in text
    assert 'chabagan_actions_total{status="applied"} 1.0' in text
    assert 'chabagan_tokens_count{model="rules"} 1.0' in text


def test_a_failing_span_is_counted_as_error() -> None:
    t = PromTelemetry()
    try:
        with t.span("llm.call"):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    assert 'chabagan_spans_total{span="llm.call",status="error"} 1.0' in t.render().decode()


def test_request_stats_and_p95_from_buckets() -> None:
    stats = RequestStats()
    for _ in range(95):
        stats.record(20, 200, at=NOW)
    for _ in range(5):
        stats.record(400, 503, at=NOW)
    minute = stats.drain()
    (only,) = minute.values()
    assert (only.requests, only.errors) == (100, 5)
    assert percentile_ms(only.buckets, 0.95) == 25  # 95th request is in the <=25 ms bucket
    assert percentile_ms(only.buckets, 0.99) == 500
    assert stats.drain() == {}


def test_requeue_keeps_minutes_when_the_store_is_down() -> None:
    stats = RequestStats()
    stats.record(10, 200, at=NOW)
    drained = stats.drain()
    stats.record(10, 500, at=NOW)
    stats.requeue(drained)
    (m,) = stats.drain().values()
    assert (m.requests, m.errors) == (2, 1)


def test_own_slo_availability_p95_and_met() -> None:
    ok = MinuteStats()
    for _ in range(99):
        ok.add(30, False)
    ok.add(30, True)
    slo = own_slo(
        [(ok.requests, ok.errors, ok.buckets)],
        60,
        0.99,
        500,
        rate_minutes=1,
        recent=[(ok.requests, ok.errors, ok.buckets)],
    )
    assert slo.availability == 0.99 and slo.p95_ms == 50 and slo.met is True
    assert slo.request_rate_per_s == 100 / 60
    empty = own_slo([], 60, 0.99, 500)
    assert empty.availability is None and empty.p95_ms is None and empty.met is None


def test_platform_tiles_match_the_stored_values() -> None:
    """ET-103: worker health, outbox depth/age, action counts, own rate and p95 come from the store."""
    repo = FakeOpsRepo()
    repo.beat("worker", "w1", NOW - timedelta(seconds=4))
    repo.outbox = (2, 12.5)
    repo.executions = {"applied": 3, "compensated": 1, "failed": 2, "queued": 1}
    m = MinuteStats()
    for _ in range(60):
        m.add(40, False)
    repo.merge_minutes("api1", {NOW.replace(second=0): m})
    tiles = OpsService(repo, OpsConfig(), "api1", now=lambda: NOW).platform_tiles()
    assert tiles["worker"] == {"healthy": True, "heartbeat_age_s": 4.0}
    assert tiles["outbox"] == {"depth": 2, "oldest_age_s": 12.5}
    assert tiles["actions"] == {"succeeded": 4, "failed": 2}
    assert tiles["api"] == {"request_rate_per_s": 0.2, "p95_ms": 50}


def test_unknown_worker_is_not_reported_healthy() -> None:
    tiles = OpsService(FakeOpsRepo(), OpsConfig(), "api1", now=lambda: NOW).platform_tiles()
    assert tiles["worker"] == {"healthy": None, "heartbeat_age_s": None}
    assert tiles["api"]["p95_ms"] is None


def test_middleware_times_requests_and_metrics_exposes_them() -> None:
    telemetry, stats = PromTelemetry(), RequestStats()
    container = Container()
    container.provide("self_telemetry", lambda c: telemetry)
    container.provide("request_stats", lambda c: stats)
    app = FastAPI()
    app.state.container = container
    app.include_router(metrics_router.router)

    @app.get("/things/{thing_id}")
    def thing(thing_id: str) -> dict[str, str]:
        return {"id": thing_id}

    metrics_router.install(app)
    client = TestClient(app)
    client.get("/things/1")
    client.get("/things/2")
    text = client.get("/metrics").text
    assert (
        'chabagan_http_request_seconds_count{method="GET",route="/things/{thing_id}",status="200"} 2.0'
        in text
    )
    assert sum(m.requests for m in stats.pending().values()) == 2  # /metrics itself is not counted
    app.state.self_telemetry_stop.set()


def test_ops_config_reads_platform_yaml_values() -> None:
    cfg = OpsConfig.from_platform(
        {
            "alerts": {"worker_stall_seconds": 90, "heartbeat_stale_seconds": 20},
            "self_slo": {"availability": 0.995, "p95_ms": 300, "window": "2h"},
        }
    )
    assert (cfg.worker_stall_seconds, cfg.heartbeat_stale_seconds, cfg.slo_window_minutes) == (90, 20, 120)
    assert (cfg.slo_availability, cfg.slo_p95_ms) == (0.995, 300.0)
