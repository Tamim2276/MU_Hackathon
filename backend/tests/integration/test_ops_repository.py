"""A8 — OpsRepository on PostgreSQL: heartbeats, minute stats, alert episodes, signals (ET-103)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from chabagan.adapters.observability.alerts import Episode
from chabagan.adapters.observability.ops_service import OpsConfig, OpsService
from chabagan.adapters.observability.requests import MinuteStats
from chabagan.adapters.persistence.sqlalchemy.base import create_all
from chabagan.adapters.persistence.sqlalchemy.repo_ops import OpsRepository
from tests.integration.sql_db import db_engine

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 5, 1, 0, 30, tzinfo=UTC)


@pytest.fixture
def repo() -> OpsRepository:
    engine = db_engine()
    create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM heartbeats; DELETE FROM alerts; DELETE FROM platform_minutes;"))
        conn.execute(text("DELETE FROM outbox; DELETE FROM executions;"))
    return OpsRepository(engine)


def test_heartbeat_upsert_and_latest(repo: OpsRepository) -> None:
    repo.beat("worker", "w1", NOW - timedelta(seconds=20))
    repo.beat("worker", "w1", NOW - timedelta(seconds=5))
    repo.beat("worker", "w2", NOW - timedelta(seconds=50))
    assert repo.latest_heartbeat("worker") == ("w1", NOW - timedelta(seconds=5))
    repo.set_cursor("alert-cursor:x", 41, NOW)
    assert repo.cursor("alert-cursor:x") == 41
    assert repo.latest_heartbeat("worker")[0] == "w1"  # type: ignore[index]  # cursors are not workers


def test_minutes_from_two_instances_merge(repo: OpsRepository) -> None:
    minute = NOW.replace(second=0)
    a, b = MinuteStats(), MinuteStats()
    for _ in range(10):
        a.add(20, False)
    b.add(800, True)
    repo.merge_minutes("api1", {minute: a})
    repo.merge_minutes("api1", {minute: a})
    repo.merge_minutes("api2", {minute: b})
    rows = sorted(repo.minutes_since(minute - timedelta(minutes=1)))
    assert [(r[0], r[1]) for r in rows] == [(1, 1), (20, 0)]


def test_alert_episode_round_trip(repo: OpsRepository) -> None:
    ep = Episode("worker_stalled", "firing", NOW, NOW, None, {"fired": {"why": "heartbeat stale"}})
    ep_id = repo.save_episode(ep, "cond", 60, "recover")
    cleared = Episode(
        "worker_stalled", "resolved", NOW, NOW, NOW + timedelta(minutes=2), {"fired": {}}, ep_id
    )
    repo.save_episode(cleared, "cond", 60, "recover")
    current = repo.current_episode("worker_stalled")
    assert (
        current is not None
        and current.state == "resolved"
        and current.cleared_at == NOW + timedelta(minutes=2)
    )
    ((only, meta),) = repo.episodes()
    assert meta == {"condition": "cond", "window_seconds": 60, "recovery_condition": "recover"}


def test_platform_signals_and_tiles_match_the_tables(repo: OpsRepository) -> None:
    engine = repo.engine
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO outbox (topic, key, payload, created_at, available_at, attempts) VALUES "
                "('action.dispatch','k1','{}', :old, :old, 0), ('action.dispatch','k2','{}', :new, :new, 0)"
            ),
            {"old": NOW - timedelta(seconds=90), "new": NOW - timedelta(seconds=5)},
        )
    depth, oldest = repo.outbox_pending(NOW)
    assert depth == 2 and oldest == pytest.approx(90.0)
    repo.beat("worker", "w1", NOW - timedelta(seconds=3))
    svc = OpsService(repo, OpsConfig(), "api1", now=lambda: NOW)
    tiles = svc.platform_tiles()
    assert tiles["outbox"] == {"depth": 2, "oldest_age_s": 90.0}
    assert tiles["worker"] == {"healthy": True, "heartbeat_age_s": 3.0}
    svc.evaluate(only=["worker_stalled"])  # outbox older than 60 s → stalled even with a fresh heartbeat
    current = repo.current_episode("worker_stalled")
    assert current is not None and current.state == "firing"
    assert current.evidence["fired"]["why"] == "outbox too old"
