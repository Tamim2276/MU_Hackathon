"""Y2 S5 — tail generator: fault live → fixture rates; fixed → baseline; 0 → down."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from chabagan.adapters.clock.clocks import FixedClock
from chabagan.adapters.persistence.memory.telemetry import InMemoryTelemetryStore
from chabagan.adapters.telemetry.fixture.catalogue import FixtureCatalogue
from chabagan.adapters.world.tail_generator import InMemoryWorld, TailGenerator, assess
from chabagan.application.usecases.analysis.replay import ReplayScenario, StartRun
from chabagan.application.usecases.analysis.tail import ExtendTail

REPO = Path(__file__).resolve().parents[4]
CAT = FixtureCatalogue(REPO / "fixtures")
POOL = ("DestinationRule/ledger-service", "trafficPolicy.connectionPool.tcp.maxConnections")
PENDING = ("DestinationRule/ledger-service", "trafficPolicy.connectionPool.http.http1MaxPendingRequests")


def _setup(scenario: str = "A", reading: str = "corrected"):
    store, world = InMemoryTelemetryStore(), InMemoryWorld()
    replay = ReplayScenario(CAT, store, store, FixedClock(datetime(2026, 12, 2, 20, tzinfo=UTC)), world)
    run = replay.start(StartRun(scenario, reading))
    run = replay.jump_to(run.id, run.window_end)
    tail = ExtendTail(TailGenerator(), store, store, world)
    return store, world, replay, run, tail


def _rate(rows) -> float:
    first = [r for r in rows if r.attempt_number == 1]
    return sum(r.failed for r in first) / len(first)


def _advance(replay, tail, run_id: str, minutes: int):
    run = replay.jump_to(run_id, replay.runs.get(run_id).clock_at + timedelta(minutes=minutes))
    tail.run_once(run_id)
    return run


def test_faulty_pool_keeps_failing_at_the_fixture_rate() -> None:  # 20 -> ~14.2%
    store, world, replay, run, tail = _setup()
    before = store.count_requests(run.id)
    run = _advance(replay, tail, run.id, 5)
    rows = store.requests(run.id, run.window_end + timedelta(seconds=1), run.clock_at).items
    assert len(rows) == store.count_requests(run.id) - before == 300 * 100
    assert abs(_rate(rows) - 0.142) < 0.01
    assert rows[0].seq == 30001 and rows[0].origin == "tail"
    assert store.get(run.id).notes["world_condition"] == "fault"


def test_restored_pool_returns_to_baseline() -> None:  # 200 -> baseline
    store, world, replay, run, tail = _setup()
    world.write(run.id, *POOL, "200")
    world.write(run.id, *PENDING, "1024")
    run = _advance(replay, tail, run.id, 10)
    rows = store.requests(run.id, run.window_end + timedelta(seconds=1), run.clock_at).items
    assert _rate(rows) < 0.003
    assert assess(run, world).mode == "recovered"


def test_one_field_fixed_is_not_recovery() -> None:
    _, world, _, run, _ = _setup()
    world.write(run.id, *POOL, "200")
    assert assess(run, world).mode == "fault"


def test_zero_connections_means_every_request_fails() -> None:
    store, world, replay, run, tail = _setup()
    world.write(run.id, *POOL, "0")
    run = _advance(replay, tail, run.id, 1)
    rows = store.requests(run.id, run.window_end + timedelta(seconds=1), run.clock_at).items
    assert _rate(rows) == 1.0


def test_tail_is_idempotent_and_deterministic() -> None:
    store, world, replay, run, tail = _setup()
    run = _advance(replay, tail, run.id, 1)
    n = store.count_requests(run.id)
    assert tail.run_once(run.id) == 0 and store.count_requests(run.id) == n
    store2, world2, replay2, run2, tail2 = _setup()
    run2 = _advance(replay2, tail2, run2.id, 1)
    a = store.requests(run.id, run.window_end, run.clock_at).items
    b = store2.requests(run2.id, run2.window_end, run2.clock_at).items
    assert [x.outcome for x in a] == [x.outcome for x in b]


def test_canary_tail_fails_only_on_canary_rows() -> None:
    store, world, replay, run, tail = _setup("B", "corrected")
    run = _advance(replay, tail, run.id, 5)
    rows = store.requests(run.id, run.window_end + timedelta(seconds=1), run.clock_at).items
    stable = [r for r in rows if not r.is_canary]
    canary = [r for r in rows if r.is_canary]
    assert _rate(stable) < 0.005 and _rate(canary) > 0.9
    assert 0.12 < len(canary) / len(rows) < 0.16


def test_tail_writes_window_metrics() -> None:
    store, world, replay, run, tail = _setup()
    run = _advance(replay, tail, run.id, 1)
    m = [x for x in store.window_metrics(run.id, "http_requests_total").items if x.origin == "tail"]
    assert m and m[0].window_start > run.window_end


def test_a_tail_that_fell_behind_catches_up_in_bounded_slices() -> None:
    """Worker down for 45 scenario minutes: each call writes at most one slice, never the whole gap."""
    from chabagan.application.usecases.analysis.tail import SLICE

    store, world, replay, run, tail = _setup()
    run = replay.jump_to(run.id, run.window_end + timedelta(minutes=45))
    calls = 0
    while tail.run_once(run.id):
        calls += 1
        last = store.last_request(run.id)
        assert last is not None and last.ts <= run.window_end + SLICE * calls
    assert calls >= 45 // int(SLICE.total_seconds() // 60)
    assert store.last_request(run.id).ts > run.clock_at - timedelta(minutes=1)  # caught up
