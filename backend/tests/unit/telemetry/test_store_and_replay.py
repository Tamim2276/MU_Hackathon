"""Y2 S2/S3 — telemetry store (memory + SQL on SQLite), natural-key dedupe, runs, replay clock."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from chabagan.adapters.clock.clocks import FixedClock, ReplayClock
from chabagan.adapters.persistence.memory.telemetry import InMemoryTelemetryStore
from chabagan.adapters.persistence.sqlalchemy.base import create_all
from chabagan.adapters.persistence.sqlalchemy.repo_telemetry import SqlTelemetryStore
from chabagan.adapters.telemetry.fixture.catalogue import FixtureCatalogue
from chabagan.application.usecases.analysis.context import StoredPlatformContext
from chabagan.application.usecases.analysis.replay import ReplayScenario, StartRun
from chabagan.domain.telemetry.models import MetricSample

REPO = Path(__file__).resolve().parents[4]
CAT = FixtureCatalogue(REPO / "fixtures")
T0 = datetime(2026, 12, 2, 20, 0, tzinfo=UTC)


class RecordingWorld:
    def __init__(self) -> None:
        self.seeded: dict[str, list[tuple[str, str, str]]] = {}

    def seed(self, run_id: str, objects: list[tuple[str, str, str]]) -> None:
        self.seeded[run_id] = objects


def _sql_store() -> SqlTelemetryStore:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    create_all(engine)
    return SqlTelemetryStore(engine)


@pytest.fixture(params=["memory", "sql"])
def store(request: pytest.FixtureRequest) -> Iterator[InMemoryTelemetryStore | SqlTelemetryStore]:
    yield InMemoryTelemetryStore() if request.param == "memory" else _sql_store()


def _replay(store, world=None) -> ReplayScenario:
    return ReplayScenario(CAT, store, store, FixedClock(T0), world)


def test_start_ingests_and_puts_clock_at_window_start(store) -> None:
    world = RecordingWorld()
    run = _replay(store, world).start(StartRun("A", "corrected", speed=10, actor="tester"))
    assert run.id == "RUN-0001" and run.status == "replaying"
    assert run.clock_at == run.window_start == T0
    assert store.count_requests(run.id) == 30000
    assert run.notes["ingest"]["inserted"]["request_observations"] == 30000
    assert run.notes["counts"]["change_events"] == 3
    assert (
        "DestinationRule/ledger-service",
        "trafficPolicy.connectionPool.tcp.maxConnections",
        "20",
    ) in world.seeded[run.id]
    # loading is not detecting: nothing is visible "as of" the clock beyond window.start
    assert store.count_requests(run.id, until=run.clock_at) == 100


def test_same_file_twice_creates_no_duplicates(store) -> None:  # ET-11
    replay = _replay(store)
    run = replay.start(StartRun("A", "part1"))
    again = replay.ingest(run.id, CAT.load("A", "part1"))
    assert sum(again["inserted"].values()) == 0
    assert again["duplicates"]["request_observations"] == 30000
    assert store.count_requests(run.id) == 30000


def test_identical_values_on_two_services_stay_two_observations(store) -> None:  # ET-12
    base = MetricSample(
        "RUN-0009", "MET-X1", "http_requests_total", {"service": "fx-rates-service"}, T0, T0, 7.0
    )
    other = replace(base, ref="MET-X2", labels={"service": "fx-rates-cache"})
    report = store.write_metrics([base, other, base])
    assert report.inserted["metric_series"] == 2 and report.duplicates["metric_series"] == 1
    got = store.window_metrics("RUN-0009", "http_requests_total", {"service": "fx-rates-service"}).items
    assert [m.ref for m in got] == ["MET-X1"]


def test_requests_window_is_inclusive_and_ordered(store) -> None:
    run = _replay(store).start(StartRun("A", "part1"))
    res = store.requests(run.id, T0, T0 + timedelta(seconds=1))
    assert len(res.items) == 200
    assert res.items[0].id == "REQ-00001"
    assert res.items[0].ts.tzinfo is not None
    assert "request_observations" in res.query and res.backend == "fixture-db"


def test_query_results_carry_query_text(store) -> None:
    run = _replay(store).start(StartRun("A", "corrected"))
    end = T0 + timedelta(minutes=5)
    logs = store.logs(run.id, T0, end, service="payments-api", contains="overflow")
    assert [x.ref for x in logs.items] == ["LOG-A1", "LOG-A2"]
    assert 'service="payments-api"' in logs.query and "overflow" in logs.query
    spans = store.spans(run.id, T0, end, trace_id="tr-a01")
    assert len(spans.items) == 3 and "tr-a01" in spans.query
    ch = store.changes(run.id, T0 - timedelta(days=30), end, sources=frozenset({"git"}))
    assert [c.ref for c in ch.items] == ["CFG-009", "CFG-014", "CFG-014b"]
    assert ch.items[1].author.kind == "human"
    m = store.window_metrics(run.id, "envoy_cluster_upstream_rq_pending_overflow")
    assert m.items[0].value == 4260 and "pending_overflow" in m.query


def test_tick_advances_30s_then_tail_after_window_end(store) -> None:
    replay = _replay(store)
    run = replay.start(StartRun("A", "part1", speed=10))
    run = replay.tick(run.id)
    assert run.clock_at == T0 + timedelta(seconds=30) and run.status == "replaying"
    run = replay.jump_to(run.id, T0 + timedelta(minutes=5))
    assert run.clock_at == run.window_end and run.status == "tail"
    run = replay.tick(run.id)
    assert run.status == "tail" and run.clock_at == run.window_end + timedelta(seconds=30)
    assert ReplayClock(store).now(run.id) == run.clock_at
    stopped = replay.stop(run.id)
    assert stopped.status == "stopped" and replay.tick(run.id).clock_at == stopped.clock_at


def test_every_replay_is_a_new_run(store) -> None:
    replay = _replay(store)
    a = replay.start(StartRun("A", "part1"))
    b = replay.start(StartRun("A", "part1"))
    assert (a.id, b.id) == ("RUN-0001", "RUN-0002")
    assert [r.id for r in store.list()] == ["RUN-0001", "RUN-0002"]
    assert store.count_requests(b.id) == 30000


def test_advanced_run_is_analysed_as_of_window_end(store) -> None:
    run = _replay(store).start(StartRun("I", "advanced"))
    assert run.status == "analysed" and run.clock_at == run.window_end
    res = store.counters(run.id, "istio_requests_total", {"reporter": "destination", "response_code": "200"})
    assert res.items and all(len(c.values) == 4320 for c in res.items)
    assert any(v is None for c in res.items for v in c.values)
    assert res.gaps


def test_platform_context_from_stored_run(store) -> None:
    replay = _replay(store)
    g = replay.start(StartRun("G", "corrected"))
    pc = StoredPlatformContext(store)
    assert pc.edge_path(g.id)[:2] == ["gateway-edge", "payments-api"]
    assert {s.id for s in pc.services(g.id) if not s.edge_path} >= {"fx-rates-cache", "settlement-service"}
    ctrl = pc.controllers(g.id)[0]
    assert ctrl.self_heal and ctrl.revert_within_seconds == 30 and ctrl.backoff_seconds[:2] == [2, 6]
    assert pc.emergency_pattern(g.id) == "^EMERGENCY-"
    w = replay.start(StartRun("gitops-sync-window", "variant"))
    assert pc.controllers(w.id)[0].sync_windows[0].kind == "deny"


def test_decision_time_overrides_clock_at_window_end(store) -> None:
    replay = _replay(store)
    run = replay.start(StartRun("F", "corrected"))
    run = replay.jump_to(run.id, run.window_end)
    assert run.status == "tail" and run.clock_at == run.window_end  # F: decision_time == window.end


def test_bad_speed_is_rejected(store) -> None:
    with pytest.raises(ValueError, match="speed"):
        _replay(store).start(StartRun("A", "part1", speed=0))
