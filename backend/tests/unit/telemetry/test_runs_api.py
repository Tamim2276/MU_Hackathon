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
