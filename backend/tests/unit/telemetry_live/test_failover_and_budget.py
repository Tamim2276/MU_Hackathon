"""A9 — automatic live ↔ backup failover (ET-98b), both paths down, breaker, bounded polling (ET-83)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from chabagan.adapters.telemetry.live.failover import BACKUP, LIVE, CircuitBreaker, FailoverTelemetry
from chabagan.adapters.telemetry.live.limiter import QueryCounter, TokenBucket
from chabagan.application.ports.telemetry import QueryResult
from chabagan.domain.shared.errors import TelemetryUnavailable

START = datetime(2026, 12, 2, 20, 0, tzinfo=UTC)
END = START + timedelta(minutes=5)


class Live:
    def __init__(self) -> None:
        self.down = False
        self.calls = 0

    def logs(self, run_id: str, start: datetime, end: datetime, **kw: object) -> QueryResult[str]:
        self.calls += 1
        if self.down:
            raise ConnectionError("loki refused")
        return QueryResult(["live line"], "loki", '{service_name=~".+"}')


class Backup:
    def __init__(self) -> None:
        self.down = False

    def logs(self, run_id: str, start: datetime, end: datetime, **kw: object) -> QueryResult[str]:
        if self.down:
            raise RuntimeError("db down")
        return QueryResult(["fixture line"], "fixture-db", "SELECT …")

    def write_logs(self, rows: list[str]) -> str:
        return "written"


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def _failover(
    live: Live, backup: Backup, clock: Clock, events: list[tuple[str, str, str]]
) -> FailoverTelemetry:
    return FailoverTelemetry(
        backup,
        logs=live,
        breaker=CircuitBreaker(3, 30, now=clock),
        on_switch=lambda frm, to, why: events.append((frm, to, why)),
    )


def test_live_answers_when_healthy() -> None:
    events: list[tuple[str, str, str]] = []
    f = _failover(Live(), Backup(), Clock(), events)
    res = f.logs("RUN-1", START, END)
    assert res.items == ["live line"] and f.path_in_use == LIVE and events == []


def test_failover_to_backup_is_automatic_labelled_and_reported_once_then_recovers() -> None:
    """ET-98b: live fails → backup answers (gap says why), one telemetry_failover event, then back to live."""
    live, clock, events = Live(), Clock(), []
    f = _failover(live, Backup(), clock, events)
    live.down = True
    res = f.logs("RUN-1", START, END)
    assert res.items == ["fixture line"] and res.degraded
    assert any("answered by fixture-db" in g for g in res.gaps)
    assert f.path_in_use == BACKUP and f.status()["last_error"].startswith("ConnectionError")
    f.logs("RUN-1", START, END)
    f.logs("RUN-1", START, END)  # third failure opens the breaker
    assert f.breaker.state == "open"
    calls = live.calls
    f.logs("RUN-1", START, END)
    assert live.calls == calls  # breaker open: live not even asked (no load on a sick backend)
    assert events == [(LIVE, BACKUP, events[0][2])]
    live.down = False
    clock.t += 31  # half-open: one probe
    assert f.logs("RUN-1", START, END).items == ["live line"]
    assert f.path_in_use == LIVE and [e[1] for e in events] == [BACKUP, LIVE]


def test_both_paths_down_stops_the_analysis() -> None:
    live, backup = Live(), Backup()
    live.down, backup.down = True, True
    with pytest.raises(TelemetryUnavailable):
        _failover(live, backup, Clock(), []).logs("RUN-1", START, END)


def test_everything_else_goes_to_the_fixture_store() -> None:
    assert _failover(Live(), Backup(), Clock(), []).write_logs([]) == "written"


def test_token_bucket_bounds_the_query_rate() -> None:
    """ET-83 (live part): 20 queries at 5/s take ≥ ~3 s of (simulated) time after the burst."""
    clock = Clock()

    def sleep(s: float) -> None:
        clock.t += s

    bucket = TokenBucket(rate=5, burst=5, now=clock, sleep=sleep)
    counter = QueryCounter()
    for _ in range(20):
        bucket.acquire()
        counter.add("prometheus")
    assert clock.t == pytest.approx(3.0)  # 5 from the burst, 15 more at 5/s
    assert counter.cycle() == {"prometheus": 20} and counter.cycle() == {}
    assert 20 / max(clock.t, 1e-9) <= 5 * 20 / 15 + 1e-9


def test_breaker_needs_consecutive_failures() -> None:
    clock = Clock()
    b = CircuitBreaker(3, 30, now=clock)
    b.failure()
    b.failure()
    b.success()
    b.failure()
    assert b.state == "closed"
    b.failure()
    b.failure()
    assert b.state == "open" and not b.allow()


class LiveWithoutRows:
    def requests(self, run_id: str, start: datetime, end: datetime) -> QueryResult[str]:
        return QueryResult([], "prometheus", "(none)", gaps=["request rows are not available"], degraded=True)


class BackupRows:
    def requests(self, run_id: str, start: datetime, end: datetime) -> QueryResult[str]:
        return QueryResult(["row"], "fixture-db", "SELECT …")


def test_a_question_live_cannot_answer_goes_to_the_backup_without_a_failover() -> None:
    events: list[tuple[str, str, str]] = []
    f = FailoverTelemetry(BackupRows(), metrics=LiveWithoutRows(), on_switch=lambda *e: events.append(e))
    res = f.requests("RUN-1", START, END)
    assert res.items == ["row"] and f.path_in_use == LIVE and events == [] and f.breaker.failures == 0
