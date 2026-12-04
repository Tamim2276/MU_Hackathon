"""A8 — the three alerts fire and clear with evidence (ET-96) and the dead-man's switch (ET-97)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from chabagan.adapters.observability.alerts import Check, definitions, step
from chabagan.adapters.observability.ops_service import OpsConfig, OpsService
from chabagan.entrypoints.api.app import create_app
from chabagan.entrypoints.wiring import Container

from .fake_ops_repo import FakeOpsRepo

T0 = datetime(2026, 12, 5, 1, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def tick(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def _service() -> tuple[OpsService, FakeOpsRepo, Clock]:
    repo, clock = FakeOpsRepo(), Clock()
    return OpsService(repo, OpsConfig(), "api-test", now=clock), repo, clock


def _state(repo: FakeOpsRepo, name: str) -> str | None:
    ep = repo.current_episode(name)
    return None if ep is None else ep.state


def test_step_fires_keeps_and_clears_only_after_the_recovery_period() -> None:
    defn = definitions()[0]  # page_burn, recovery 300 s
    fired = step(defn, None, Check(True, {"x": 1}), T0)
    assert fired.kind == "fire" and fired.episode is not None and fired.episode.state == "firing"
    quiet = step(defn, fired.episode, Check(False, {}), T0 + timedelta(seconds=299))
    assert quiet.kind == "none"  # still firing: not quiet long enough
    cleared = step(defn, fired.episode, Check(False, {"y": 2}), T0 + timedelta(seconds=300))
    assert cleared.kind == "clear" and cleared.episode is not None
    assert cleared.episode.cleared_at == T0 + timedelta(seconds=300)
    assert cleared.episode.evidence == {"fired": {"x": 1}, "cleared": {"y": 2}}


def test_every_definition_names_condition_window_and_recovery() -> None:
    names = [d.name for d in definitions()]
    assert names == ["page_burn", "worker_stalled", "self_heal_reverted_platform_action"]
    for d in definitions():
        assert d.condition and d.recovery_condition and d.window_seconds > 0 and d.recovery_seconds > 0


def test_page_burn_fires_and_clears_with_evidence() -> None:
    svc, repo, clock = _service()
    repo.beat("worker", "w1", clock.now)
    repo.paging = {
        "snapshot_id": 7,
        "run_id": "RUN-T",
        "service": "svc",
        "fired_tiers": [1],
        "reason": "tier 1",
    }
    svc.evaluate(only=["page_burn"])
    assert _state(repo, "page_burn") == "firing"
    assert repo.current_episode("page_burn").evidence["fired"]["snapshot_id"] == 7  # type: ignore[union-attr]
    repo.paging = None
    clock.tick(120)
    svc.evaluate(only=["page_burn"])
    assert _state(repo, "page_burn") == "firing"
    clock.tick(300)
    svc.evaluate(only=["page_burn"])
    assert _state(repo, "page_burn") == "resolved"
    assert len([e for e, _ in repo.rows if e.name == "page_burn"]) == 1  # one episode, not one per tick


def test_worker_stalled_fires_on_a_stale_heartbeat_and_clears_when_fresh_for_a_minute() -> None:
    svc, repo, clock = _service()
    repo.beat("worker", "w1", clock.now)
    svc.evaluate(only=["worker_stalled"])
    assert _state(repo, "worker_stalled") is None  # healthy: nothing recorded
    clock.tick(31)
    svc.evaluate(only=["worker_stalled"])
    ep = repo.current_episode("worker_stalled")
    assert ep is not None and ep.state == "firing"
    assert ep.evidence["fired"]["why"] == "heartbeat stale"
    repo.beat("worker", "w1", clock.now)  # worker is back
    clock.tick(30)
    repo.beat("worker", "w1", clock.now)
    svc.evaluate(only=["worker_stalled"])
    assert _state(repo, "worker_stalled") == "firing"  # healthy for less than the recovery minute
    clock.tick(30)
    repo.beat("worker", "w1", clock.now)
    svc.evaluate(only=["worker_stalled"])
    assert _state(repo, "worker_stalled") == "resolved"


def test_worker_stalled_fires_when_the_outbox_is_too_old() -> None:
    svc, repo, clock = _service()
    repo.beat("worker", "w1", clock.now)
    repo.outbox = (3, 61.0)
    svc.evaluate(only=["worker_stalled"])
    ep = repo.current_episode("worker_stalled")
    assert ep is not None and ep.state == "firing" and ep.evidence["fired"]["outbox_oldest_age_s"] == 61.0


def test_self_heal_revert_fires_once_per_new_event_and_clears_after_ten_minutes() -> None:
    svc, repo, clock = _service()
    repo.events["self_heal_reverted"] = {"event_id": 41, "record_id": "INC-9", "note": "argocd reverted"}
    svc.evaluate(only=["self_heal_reverted_platform_action"])
    ep = repo.current_episode("self_heal_reverted_platform_action")
    assert ep is not None and ep.state == "firing" and ep.evidence["fired"]["event_id"] == 41
    clock.tick(599)
    svc.evaluate(only=["self_heal_reverted_platform_action"])
    assert _state(repo, "self_heal_reverted_platform_action") == "firing"
    clock.tick(1)
    svc.evaluate(only=["self_heal_reverted_platform_action"])
    assert _state(repo, "self_heal_reverted_platform_action") == "resolved"
    svc.evaluate(only=["self_heal_reverted_platform_action"])  # the same event never re-fires
    assert _state(repo, "self_heal_reverted_platform_action") == "resolved"


def test_dead_mans_switch_is_evaluated_by_the_api_when_the_worker_is_dead() -> None:
    """ET-97: no heartbeat → GET /alerts on an API instance records worker_stalled firing."""
    svc, repo, _ = _service()
    container = Container()
    container.provide("ops_service", lambda c: svc)
    app = create_app()
    app.state.container = container
    body = TestClient(app).get("/alerts").json()
    by_name = {a["name"]: a for a in body["alerts"]}
    assert by_name["worker_stalled"]["state"] == "firing"
    assert by_name["page_burn"]["state"] == "ok"
    assert body["episodes"][0]["evidence"]["fired"]["why"] == "no worker heartbeat"
    assert by_name["worker_stalled"]["recovery_condition"]
