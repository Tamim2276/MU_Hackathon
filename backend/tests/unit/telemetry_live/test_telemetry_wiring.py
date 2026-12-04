"""A9 — telemetry.mode selects the live path; GET /telemetry/status reports it."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from chabagan.entrypoints.api.app import create_app
from chabagan.entrypoints.wiring import Container, telemetry_live


def _container(tmp_path: Path, mode: str) -> Container:
    (tmp_path / "platform.yaml").write_text(
        f"telemetry: {{ mode: {mode}, query_rate_per_second: 5, live: {{ prometheus: http://p:9090 }} }}\n",
        encoding="utf-8",
    )
    c = Container()
    settings = SimpleNamespace(config_path=tmp_path)
    c.provide("settings", lambda _c: settings)
    c.provide("telemetry_store", lambda _c: object())
    telemetry_live.register(c, settings)
    return c


def test_fixture_mode_registers_no_live_path(tmp_path: Path) -> None:
    c = _container(tmp_path, "fixture")
    try:
        c.get("live_telemetry")
        raise AssertionError("live_telemetry must not exist in fixture mode")
    except KeyError:
        pass
    assert c.get("telemetry_status")()["path_in_use"] == "fixture-db"


def test_failover_mode_builds_the_failover_adapter(tmp_path: Path) -> None:
    c = _container(tmp_path, "failover")
    live = c.get("live_telemetry")
    assert live.live["metrics"].backend.base_url == "http://p:9090"
    assert live.live["metrics"].backend.limiter.rate == 5
    status = c.get("telemetry_status")()
    assert status["mode"] == "failover" and status["path_in_use"] == "live" and status["breaker"] == "closed"


def test_status_route_answers(tmp_path: Path) -> None:
    app = create_app()
    app.state.container = _container(tmp_path, "fixture")
    body = TestClient(app).get("/telemetry/status").json()
    assert body["mode"] == "fixture" and body["path_in_use"] == "fixture-db"
