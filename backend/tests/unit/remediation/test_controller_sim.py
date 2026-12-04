"""Controller simulator (R4 S4): Argo CD self-heal, backoff, Flux interval, deny windows (scenario G)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from chabagan.application.usecases.decision.controller_sim import ControllerSimulator
from chabagan.application.usecases.decision.plans import TargetFacts
from chabagan.application.usecases.decision.target_facts import PlatformFacts
from chabagan.domain.remediation.gitops import active_deny_end, deny_window_end, owns
from chabagan.domain.safety.context import Controller
from chabagan.domain.shared.events import EventType
from chabagan.domain.telemetry import context as fixture_context
from chabagan.domain.telemetry.models import ChangeEvent, Principal, SyncWindow
from tests.unit.remediation.test_action_executor import FIELD, T0, run
from tests.unit.remediation.test_dispatcher import TARGET, seeded

ROOT = Path(__file__).resolve().parents[4]
ARGO = Controller("argocd", "argocd", owns_target=True, self_heal=True, revert_within_seconds=30)


class MovingClock:
    def __init__(self) -> None:
        self.at = T0

    def now(self, run_id: str | None = None) -> datetime:
        return self.at


class Fixed:
    def __init__(self, *controllers: Controller) -> None:
        self.controllers = list(controllers)

    def facts(self, run_id, action) -> TargetFacts:
        return TargetFacts(controllers=self.controllers)


def applied(env, *controllers: Controller):
    factory, world, iid, act, incidents, ex, dispatcher = seeded(env)
    run(ex, iid, act, "k-1")
    dispatcher.run_once()  # applied at T0: maxConnections 20 -> 200, out of band
    clock = MovingClock()
    return world, iid, incidents, ex, clock, ControllerSimulator(factory, world, Fixed(*controllers), clock)


def test_g_flap_out_of_band_fix_reverted_within_30s_scenario_time(env) -> None:
    world, iid, incidents, ex, clock, sim = applied(env, ARGO)
    clock.at = T0 + timedelta(seconds=29)
    assert sim.run_once() == 0 and world.read("RUN-0001", TARGET, FIELD) == "200"
    clock.at = T0 + timedelta(seconds=30)
    assert sim.run_once() == 1
    assert world.read("RUN-0001", TARGET, FIELD) == "20"  # back to what Git says: the fix is gone
    assert ex.executions(iid)[0].status == "reverted"
    [event] = [e for e in incidents.history(iid) if e.event_type is EventType.SELF_HEAL_REVERTED]
    assert (event.payload["controller"], event.payload["target"]) == ("argocd", TARGET)
    assert sim.run_once() == 0  # reverted once, not again


def test_backoff_list_sets_the_first_revert(env) -> None:
    backoff = Controller("argocd", "argocd", True, True, 30, backoff_seconds=(2, 6, 18, 54, 162, 300))
    world, _, _, _, clock, sim = applied(env, backoff)
    clock.at = T0 + timedelta(seconds=2)
    assert sim.run_once() == 1 and world.read("RUN-0001", TARGET, FIELD) == "20"


def test_flux_reverts_on_its_interval(env) -> None:
    flux = Controller("flux", "flux", owns_target=True, self_heal=True, interval_seconds=600)
    world, _, _, _, clock, sim = applied(env, flux)
    clock.at = T0 + timedelta(seconds=599)
    assert sim.run_once() == 0
    clock.at = T0 + timedelta(seconds=600)
    assert sim.run_once() == 1 and world.read("RUN-0001", TARGET, FIELD) == "20"


def test_deny_window_holds_the_controller_and_records_sync_skipped_once(env) -> None:
    held = Controller("argocd", "argocd", True, True, 30, deny_window_ends=T0 + timedelta(hours=1))
    world, iid, incidents, ex, clock, sim = applied(env, held)
    for minutes in (1, 5):
        clock.at = T0 + timedelta(minutes=minutes)
        assert sim.run_once() == 0
    assert world.read("RUN-0001", TARGET, FIELD) == "200"
    types = [e.event_type for e in incidents.history(iid)]
    assert types.count(EventType.SYNC_SKIPPED) == 1 and ex.executions(iid)[0].status == "applied"


def test_no_owner_or_no_self_heal_never_reverts(env) -> None:
    other = Controller("argocd", "argocd", owns_target=False, self_heal=True, revert_within_seconds=30)
    manual = Controller("argocd", "argocd", owns_target=True, self_heal=False)
    world, _, _, _, clock, sim = applied(env, other, manual)
    clock.at = T0 + timedelta(hours=1)
    assert sim.run_once() == 0 and world.read("RUN-0001", TARGET, FIELD) == "200"


# ---------- pure domain: ownership and deny windows ----------


def test_deny_window_daily_schedule_in_its_timezone() -> None:
    w = SyncWindow("deny", "0 1 * * *", "3h", ["infra-mesh"], False, "Asia/Dhaka", True)
    at = datetime(2026, 12, 2, 20, 5, tzinfo=UTC)  # 02:05 in Dhaka
    assert deny_window_end(w, at) == datetime(2026, 12, 2, 22, 0, tzinfo=UTC)  # 04:00 Dhaka
    assert deny_window_end(w, at + timedelta(hours=3)) is None
    late = SyncWindow("deny", "0 23 * * *", "3h", [], False, None, None)
    assert deny_window_end(late, datetime(2026, 12, 3, 1, 0, tzinfo=UTC)) == datetime(
        2026, 12, 3, 2, 0, tzinfo=UTC
    )
    assert deny_window_end(SyncWindow("deny", "0 1 * * 1-5", "3h", [], False, None, None), at) is None
    assert deny_window_end(SyncWindow("allow", "0 1 * * *", "3h", [], False, None, None), at) is None


def test_variant_sync_window_is_open_at_the_end_of_its_window() -> None:
    raw = json.loads((ROOT / "fixtures/advanced/variants/gitops-sync-window.json").read_text())
    [argo] = fixture_context.controllers(raw["context"])
    end = datetime.fromisoformat(raw["window"]["end"])
    assert active_deny_end(argo, end) is not None  # the fixture says active_at_end: true


def test_owns_matches_repository_or_path_prefix() -> None:
    raw = json.loads((ROOT / "fixtures/corrected/scenario-G.compact.json").read_text())
    [argo] = fixture_context.controllers(raw["context"])
    assert owns(argo, "infra/mesh", "destinationrules/ledger-service.yaml")
    assert owns(argo, None, "infra/mesh/destinationrules/ledger-service.yaml")
    assert not owns(argo, "apps/payments", "deploy.yaml")
    assert not owns(argo, "infra/mesh-legacy", None)


# ---------- PlatformFacts: the guards get real facts for scenario G ----------


class Changes:
    def __init__(self, events):
        self.events = events

    def changes(self, run_id, start, end, *, sources=None):
        if run_id != "RUN-G":
            raise KeyError(run_id)
        return type("R", (), {"items": self.events})()


class Platform:
    def __init__(self, ctx):
        self.ctx = ctx

    def controllers(self, run_id):
        return fixture_context.controllers(self.ctx)


def test_platform_facts_scenario_g_argo_owns_the_destination_rule() -> None:
    raw = json.loads((ROOT / "fixtures/corrected/scenario-G.compact.json").read_text())
    rev = raw["config_revisions"][0]
    change = ChangeEvent(
        run_id="RUN-G",
        ref=rev["id"],
        source="git",
        at=datetime.fromisoformat(rev["synced_at"]),
        repo=rev["repository"],
        path=rev["path"],
        object_kind=rev["object_kind"],
        object_name=rev["object_name"],
        field=rev["field"],
        author=Principal(rev["author"], "human"),
        message=rev["message"],
        committed_at=datetime.fromisoformat(rev["committed_at"]),
    )
    facts = PlatformFacts(Platform(raw["context"]), Changes([change]), MovingClock())
    action = type("A", (), {"target": f"{rev['object_kind']}/{rev['object_name']}"})()
    got = facts.facts("RUN-G", action)
    [argo] = got.controllers
    assert argo.owns_target and argo.self_heal and argo.revert_after(0) == 2  # corrected: backoff list
    assert got.last_change is not None and got.last_change.author == rev["author"]
    other = type("A", (), {"target": "Deployment/other"})()
    assert not facts.facts("RUN-G", other).controllers[0].owns_target
    assert facts.facts("RUN-UNKNOWN", action) == TargetFacts()


def test_wired_in_the_container() -> None:
    from chabagan.adapters.config.settings import Settings
    from chabagan.entrypoints import wiring

    c = wiring.build(Settings(database_url="memory://"))
    assert isinstance(c.get("controller_sim"), ControllerSimulator)
    assert isinstance(c.get("guard_facts"), PlatformFacts)
