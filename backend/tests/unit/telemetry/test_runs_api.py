"""Y2 S3 — runs and scenarios routers, worker loops (in-process, memory store)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chabagan.adapters.config.settings import Settings
from chabagan.application.usecases.analysis.replay import StartRun
from chabagan.entrypoints.api.app import create_app
from chabagan.entrypoints.wiring import build
from chabagan.entrypoints.wiring.analysis import container_dep
from chabagan.entrypoints.worker.loops import replay_ticker, tail

REPO = Path(__file__).resolve().parents[4]


@pytest.fixture()
def container():
    return build(
        Settings(
            _env_file=None,
            database_url="memory://",
            config_dir=str(REPO / "config"),
            fixtures_dir=str(REPO / "fixtures"),
        )
    )


@pytest.fixture()
def client(container) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[container_dep] = lambda: container
    yield TestClient(app)


def test_scenarios_lists_every_reading(client: TestClient) -> None:
    body = client.get("/scenarios").json()
    readings = {(s["scenario"], s["reading"]) for s in body}
    assert ("A", "part1") in readings and ("A", "corrected") in readings and ("I", "advanced") in readings
    assert ("http2", "variant") in readings


def test_post_run_returns_201_and_clock_at_window_start(client: TestClient) -> None:
    res = client.post(
        "/runs", json={"scenario": "A", "reading": "corrected", "speed": 10}, headers={"X-Actor": "yeaser"}
    )
    assert res.status_code == 201
    run = res.json()
    assert run["id"] == "RUN-0001" and run["status"] == "replaying"
    assert run["clock_at"] == "2026-12-02T20:00:00Z" and run["clock_display"] == "2026-12-03 02:00:00 BST"
    assert run["visible_requests"] == 100 and run["counts"]["request_observations"] == 30000
    assert run["created_by"] == "yeaser"
    assert client.get("/runs").json()[0]["id"] == "RUN-0001"
    assert client.get("/services").json()["edge_path"][0] == "gateway-edge"


def test_unknown_run_and_scenario_are_404_with_code(client: TestClient) -> None:
    res = client.get("/runs/RUN-0099")
    assert res.status_code == 404 and res.json()["detail"]["error"] == "NOT_FOUND"
    res = client.post("/runs", json={"scenario": "Z", "reading": "part1"})
    assert res.status_code == 404 and "Z/part1" in res.json()["detail"]["message"]


def test_invalid_speed_is_422(client: TestClient) -> None:
    assert client.post("/runs", json={"scenario": "A", "speed": 0}).status_code == 422


def test_advance_and_stop(client: TestClient) -> None:
    run_id = client.post("/runs", json={"scenario": "A", "reading": "corrected"}).json()["id"]
    run = client.post(
        f"/runs/{run_id}/advance", json={"ticks": 11}
    ).json()  # 10 ticks to window.end + 30 s of tail
    assert run["status"] == "tail" and run["visible_requests"] == 30000 + 30 * 100
    stopped = client.post(f"/runs/{run_id}/stop").json()
    assert stopped["status"] == "stopped"


def test_worker_loops_tick_and_extend_tail(container) -> None:
    run = container.get("replay").start(StartRun("A", "part1", speed=30))
    replay_ticker._last_tick.clear()
    assert replay_ticker.tick_due_runs(container, now=100.0) == []  # first sight starts the timer
    assert replay_ticker.tick_due_runs(container, now=100.5) == []  # 30 / 30 = 1 s interval
    assert replay_ticker.tick_due_runs(container, now=101.0) == [run.id]
    for i in range(12):
        replay_ticker.tick_due_runs(container, now=102.0 + i)
    assert container.get("run_repository").get(run.id).status == "tail"
    assert tail.extend_tails(container) > 0
    assert replay_ticker.LOOP.name == "replay_ticker" and tail.LOOP.name == "tail"


class _FakeIncidents:
    def __init__(self, statuses: list[str]) -> None:
        self.statuses = statuses

    def list(self, **_: object) -> list[dict[str, str]]:
        return [{"status": s} for s in self.statuses]


class _FakeContainer:
    def __init__(self, statuses: list[str]) -> None:
        self.incidents = _FakeIncidents(statuses)

    def get(self, name: str) -> object:
        assert name == "incident_service"
        return self.incidents


def _tail_run(minutes_after_end: int):
    from types import SimpleNamespace

    from chabagan.domain.shared.time import parse_instant

    end = parse_instant("2026-12-02T20:05:00Z")
    return SimpleNamespace(
        id="RUN-X",
        status="tail",
        window_end=end,
        clock_at=end + replay_ticker.timedelta(minutes=minutes_after_end),
    )


def test_tail_clock_holds_while_every_incident_waits_for_a_human() -> None:
    run = _tail_run(5)
    assert not replay_ticker.needs_clock(_FakeContainer(["AWAITING_APPROVAL"]), run)
    assert not replay_ticker.needs_clock(_FakeContainer(["ATTRIBUTED", "RESOLVED", "ESCALATED"]), run)
    # the fix is running or being verified: the tail must keep producing telemetry
    assert replay_ticker.needs_clock(_FakeContainer(["EXECUTING"]), run)
    assert replay_ticker.needs_clock(_FakeContainer(["AWAITING_APPROVAL", "VERIFYING"]), run)
    assert replay_ticker.needs_clock(_FakeContainer(["DETECTED"]), run)


def test_tail_without_an_incident_stops_after_the_idle_limit() -> None:
    assert replay_ticker.needs_clock(_FakeContainer([]), _tail_run(5))
    assert not replay_ticker.needs_clock(_FakeContainer([]), _tail_run(31))


def test_replaying_runs_always_advance() -> None:
    run = _tail_run(0)
    run.status = "replaying"
    assert replay_ticker.needs_clock(_FakeContainer(["AWAITING_APPROVAL"]), run)


def test_no_tail_runs_past_the_hard_ceiling_even_with_an_incident_being_worked_on() -> None:
    """A stuck EXECUTING incident must not grow the run's data without limit (worker ran out of memory)."""
    limit = int(replay_ticker.MAX_TAIL.total_seconds() // 60)
    assert replay_ticker.needs_clock(_FakeContainer(["EXECUTING"]), _tail_run(limit - 1))
    assert not replay_ticker.needs_clock(_FakeContainer(["EXECUTING"]), _tail_run(limit))
    assert not replay_ticker.needs_clock(_FakeContainer(["DETECTED"]), _tail_run(21 * 60))
