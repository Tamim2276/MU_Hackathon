"""Y4 — config versions, indicator API, recompute on stored data, detector (ET-04, ET-05, ET-17)."""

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
from chabagan.entrypoints.worker.loops.detector import detect_all

REPO = Path(__file__).resolve().parents[4]


def _container(db: str = "memory://"):
    return build(
        Settings(
            _env_file=None,
            database_url=db,
            config_dir=str(REPO / "config"),
            fixtures_dir=str(REPO / "fixtures"),
        )
    )


@pytest.fixture()
def container():
    return _container()


@pytest.fixture()
def client(container) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[container_dep] = lambda: container
    yield TestClient(app)


def _replay_to_end(container, scenario: str, reading: str = "corrected", ticks: int = 10) -> str:
    """Start a run and let the detector see every tick (the worker does this on its own)."""
    run = container.get("replay").start(StartRun(scenario, reading))
    detect_all(container)
    for _ in range(ticks):
        container.get("replay").tick(run.id)
        detect_all(container)
    return run.id


# ---------------------------------------------------------------- config + indicators API


def test_get_slo_shows_objective_rules_ladder_and_version(client: TestClient) -> None:
    body = client.get("/slo").json()
    svc = body["services"]["payments-api"]
    assert body["version"] == 1 and svc["objective"] == 0.999
    assert [r["id"] for r in svc["exclusions"]] == [
        "canary-route",
        "mesh-local-rate-limit",
        "retried-attempt",
    ]
    assert svc["exclusions"][0]["description"] == "canary-route: is_canary = true"
    assert svc["ladder"][0]["label"] == "tier 1: 1h + 5m >= 14.4x"
    assert svc["ladder"][0]["page_threshold_error_rate"] == pytest.approx(0.0144)


@pytest.mark.parametrize("bad", [1.0, 0, 1.5])
def test_invalid_objective_is_422_naming_the_field(client: TestClient, bad: float) -> None:  # ET-05
    res = client.patch("/slo/payments-api", json={"objective": bad, "reason": "try"})
    assert res.status_code == 422
    err = res.json()["detail"]
    assert err["error"] == "VALIDATION_FAILED" and "objective" in err["message"]
    assert client.get("/slo").json()["version"] == 1  # nothing stored


def test_reason_is_required_and_unknown_service_is_404(client: TestClient) -> None:
    assert client.patch("/slo/payments-api", json={"objective": 0.99}).status_code == 422
    res = client.patch("/slo/payments-apii", json={"objective": 0.99, "reason": "x"})
    assert res.status_code == 404 and res.json()["detail"]["error"] == "NOT_FOUND"


def test_objective_change_recomputes_on_the_same_stored_rows(client: TestClient, container) -> None:  # ET-04
    run_id = container.get("replay").start(StartRun("A", "corrected")).id
    for _ in range(10):
        container.get("replay").tick(run_id)
    rows_before = container.get("telemetry_store").count_requests(run_id)
    before = client.post("/indicators/recompute", json={"run_id": run_id}).json()[0]
    assert (
        before["single_window_burn"]["burn"] == pytest.approx(142, rel=1e-3) and before["config_version"] == 1
    )

    res = client.patch(
        "/slo/payments-api",
        json={"objective": 0.99, "reason": "reviewer asked for 99%"},
        headers={"X-Actor": "yeaser", "X-Role": "platform_engineer"},
    )
    assert res.status_code == 200 and res.json()["version"] == 2
    after = client.post("/indicators/recompute", json={"run_id": run_id}).json()[0]
    assert after["single_window_burn"]["burn"] == pytest.approx(14.2, rel=1e-3)
    assert after["config_version"] == 2 and after["tiers"][0]["fired"] is False
    assert container.get("telemetry_store").count_requests(run_id) == rows_before  # no re-ingest
    versions = client.get("/config/versions", params={"kind": "slo"}).json()
    assert [(v["id"], v["source"], v["actor"]) for v in versions] == [
        (1, "file", "system"),
        (2, "api", "yeaser"),
    ]
    events = container.get("event_publisher_fallback").events
    assert (
        events
        and events[-1].event_type.value == "config_changed"
        and events[-1].note == "reviewer asked for 99%"
    )
    assert client.get(f"/indicators/{after['id']}").json()["config_version"] == 2
    assert (
        client.get("/indicators", params={"run_id": run_id, "service": "payments-api"}).json()["id"]
        == after["id"]
    )


def test_toggling_an_exclusion_through_the_api(client: TestClient, container) -> None:
    run_id = container.get("replay").start(StartRun("B", "corrected")).id
    for _ in range(10):
        container.get("replay").tick(run_id)
    client.patch("/slo/payments-api", json={"exclusions": {"canary-route": False}, "reason": "audit"})
    snap = client.post("/indicators/recompute", json={"run_id": run_id}).json()[0]
    canary = snap["exclusions"][0]
    assert canary["enabled"] is False and canary["removed"] == 0
    assert snap["sli"] == pytest.approx(0.858, abs=1e-6)


def test_indicator_unknowns_are_404(client: TestClient, container) -> None:
    assert (
        client.get("/indicators", params={"run_id": "RUN-0404", "service": "payments-api"}).status_code == 404
    )
    assert client.get("/indicators/999").status_code == 404
    run_id = container.get("replay").start(StartRun("A", "part1")).id
    res = client.get("/indicators", params={"run_id": run_id, "service": "nope"})
    assert res.status_code == 404


def test_snapshot_dto_shape_matches_plan_6_5(client: TestClient, container) -> None:
    run_id = _replay_to_end(container, "B")
    body = client.get("/indicators", params={"run_id": run_id, "service": "payments-api"}).json()
    for key in (
        "id",
        "run_id",
        "service",
        "kind",
        "subject",
        "as_of",
        "path",
        "config_version",
        "objective",
        "sli",
        "error_rate",
        "totals",
        "exclusions",
        "single_window_burn",
        "tiers",
        "assumption",
        "budget",
        "other_path",
        "decision",
        "no_data",
    ):
        assert key in body, key
    assert body["as_of"] == "2026-12-02T20:05:00Z"
    assert body["totals"]["user_visible"] == 25758 and body["totals"]["user_visible_errors"] == 18
    assert body["tiers"][0]["long"] == "1h" and body["single_window_burn"]["window"] == "5m"
    assert body["other_path"]["agrees"] is True
    assert body["decision"]["severity_hint"] == "SEV-2"


# ---------------------------------------------------------------- detector


def test_a_opens_one_sev1_incident_across_many_ticks(container) -> None:
    container.provide("incident_command", lambda c: c.get("incident_sink_fallback"))  # the stand-in sink
    run_id = _replay_to_end(container, "A")
    sink = container.get("incident_sink_fallback")
    burn = [d for d in container.get("detections").list(run_id) if d.kind == "burn"]
    assert len(burn) == 1 and burn[0].severity_hint == "SEV-1" and burn[0].incident_id == "INC-0001"
    assert len(sink.opened) == 1
    assert "tier 1 fired" in burn[0].summary
    # opened at the first tick where the burn crossed with enough events, not at load time
    assert burn[0].as_of > container.get("run_repository").get(run_id).window_start


def test_corrected_b_canary_is_sev2_without_page(container) -> None:
    run_id = _replay_to_end(container, "B")
    kinds = {d.kind: d for d in container.get("detections").list(run_id)}
    assert "burn" not in kinds and kinds["canary"].severity_hint == "SEV-2"
    assert "no page" in kinds["canary"].summary


def test_c_burn_detection_reports_shed_rate(container) -> None:
    run_id = _replay_to_end(container, "C")
    burn = next(d for d in container.get("detections").list(run_id) if d.kind == "burn")
    assert "shed rate 30%" in burn.summary
    latest = container.get("snapshots").latest(run_id, "payments-api")
    assert latest["decision"]["fired_tiers"] == [3, 4]


def test_d_is_sev1(container) -> None:
    run_id = _replay_to_end(container, "D")
    burn = next(d for d in container.get("detections").list(run_id) if d.kind == "burn")
    assert burn.severity_hint == "SEV-1"


def test_e_pod_health_is_sev2_and_names_the_pod(container) -> None:
    run_id = _replay_to_end(container, "E")
    dets = container.get("detections").list(run_id)
    assert [d.kind for d in dets] == ["pod_health"]
    assert dets[0].subject == "payments-api-7d9f8c6b5-x4k2p" and dets[0].severity_hint == "SEV-2"


def test_detector_skips_unchanged_clock_and_stopped_runs(container) -> None:
    run_id = _replay_to_end(container, "A", ticks=2)
    n = container.get("snapshots").count(run_id)
    detect_all(container)
    assert container.get("snapshots").count(run_id) == n  # same clock → no new evaluation
    container.get("replay").stop(run_id)
    container.get("replay").tick(run_id)
    assert detect_all(container) == 0


def test_dashboard_data_tiles(container) -> None:
    _replay_to_end(container, "A")
    tile = container.get("dashboard_data")()[0]
    assert tile["service"] == "payments-api" and tile["user_visible_error_rate"] == pytest.approx(0.142)
    assert tile["burn"]["tier_fired"] == 1 and tile["burn"]["short"]["window"] == "5m"
    assert tile["budget_remaining_pct"] == pytest.approx(98.36, abs=0.01)
    assert tile["excluded"] == {"canary-route": 0, "mesh-local-rate-limit": 0, "retried-attempt": 0}
    assert tile["request_rate_per_s"] == pytest.approx(100, rel=0.01)


def test_snapshots_detections_budget_survive_restart(tmp_path: Path) -> None:  # ET-17 (SQLite file stand-in)
    url = f"sqlite:///{(tmp_path / 'chabagan.db').as_posix()}"
    first = _container(url)
    run_id = _replay_to_end(first, "A")
    snap = first.get("snapshots").latest(run_id, "payments-api")
    first.get("db_engine").dispose()

    second = _container(url)  # every process restarted: new engine, new container
    again = second.get("snapshots").latest(run_id, "payments-api")
    assert again == snap and again["budget"]["consumed_pct"] == pytest.approx(1.64, abs=0.01)
    assert [d.kind for d in second.get("detections").list(run_id)] == ["burn"]
    assert second.get("run_repository").get(run_id).clock_at.isoformat() == "2026-12-02T20:05:00+00:00"
    assert second.get("slo_config_source").current()[0] == 1  # same file → no new version
    assert second.get("telemetry_store").count_requests(run_id) == 30000
    second.get("db_engine").dispose()


def test_burn_detection_survives_a_missing_single_window_burn() -> None:
    """A tier can fire while the 5-minute window has no burn value (tail data); the summary must not crash."""
    import dataclasses

    c = _container()
    run_id = _replay_to_end(c, "A", "corrected")
    run = c.get("run_repository").get(run_id)
    snap, _ = c.get("indicators").compute(run_id, "payments-api", at=run.clock_at)
    assert snap.decision.get("fired_tiers")
    broken = dataclasses.replace(snap, single_window_burn={"window": "5m", "burn": None})
    found = c.get("detector")._detections(run, "payments-api", broken)
    burn = next(d for d in found if d.kind == "burn")
    assert "burn n/a" in burn.summary
