"""R9 (R11): Git PR remediation saga: field-level revert, CI, merge, sync, compensation, variants."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from chabagan.adapters.persistence.memory.uow import InMemoryUnitOfWork
from chabagan.adapters.persistence.memory.world import InMemoryWorldState
from chabagan.adapters.remediation.git_pr import GitPullRequest, RoutedRemediation
from chabagan.adapters.remediation.simulated_cluster import SimulatedCluster
from chabagan.application.ports.incidents import Detection
from chabagan.application.ports.remediation import RemediationCommand
from chabagan.application.usecases.decision.actions import ActionExecutor
from chabagan.application.usecases.decision.dispatch import Dispatcher
from chabagan.application.usecases.decision.gitops_sync import GitOpsSync
from chabagan.application.usecases.decision.incidents import IncidentService
from chabagan.application.usecases.decision.plans import AutonomyPolicy, PlanService
from chabagan.domain.remediation.pull_request import (
    ci_errors,
    get_field,
    set_field,
    spec_field,
    sync_plan,
)
from chabagan.domain.safety import Controller, GuardContext, SafetyConfig
from chabagan.domain.safety.guards import SelfHealOwner, SyncWindow
from chabagan.domain.shared.events import EventType
from chabagan.domain.telemetry import context as fixture_context
from tests.unit.remediation.test_action_executor import Att

ROOT = Path(__file__).resolve().parents[4]
VARIANTS = ROOT / "fixtures" / "advanced" / "variants"
SAFETY = SafetyConfig.from_mapping(yaml.safe_load((ROOT / "config" / "safety.yaml").read_text()))
TARGET = "DestinationRule/ledger-service"
MC = "trafficPolicy.connectionPool.tcp.maxConnections"
PENDING = "trafficPolicy.connectionPool.http.http1MaxPendingRequests"
RUN = "RUN-0001"


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def now(self, run_id: str | None = None) -> datetime:
        return self.at


def variant(name: str) -> dict:
    return json.loads((VARIANTS / f"gitops-{name}.json").read_text())


def desired_from(raw: dict):
    """What Git says in a fixture: the latest committed value per (object, field)."""
    latest: dict[tuple[str, str], tuple] = {}
    for e in sorted(raw["change_events"], key=lambda e: e["at"]):
        if e.get("source") == "git" and e.get("field") and e.get("path") and e.get("current") is not None:
            target = "DestinationRule/" + Path(e["path"]).stem
            latest[(target, e["field"])] = (e["repo"], e["path"], target, e["field"], str(e["current"]))
    rows = list(latest.values())
    return lambda run_id: rows


def saga(tmp_path: Path, raw: dict, live: dict[str, str] | None = None):
    """A PR adapter over a variant's own Git history, controllers and clock (window end)."""
    world = InMemoryWorldState()
    rows = desired_from(raw)(RUN)
    world.seed(RUN, [(t, f, v) for _, _, t, f, v in rows if t == TARGET])
    for f, v in (live or {}).items():
        world.write(RUN, TARGET, f, v)
    controllers = fixture_context.controllers(raw["context"])
    clock = Clock(datetime.fromisoformat(raw["window"]["end"]).astimezone(UTC))
    git = GitPullRequest(
        tmp_path, world, desired_from(raw), lambda run_id: controllers, clock, value_rules=SAFETY.value_rules
    )
    return git, world, clock


def cmd(field: str = MC, to: str = "200", key: str = "k-1", frm: str | None = "20") -> RemediationCommand:
    return RemediationCommand(RUN, "ACT-1", f"{key}:{field}", "open_revert_pr", TARGET, field, frm, to)


def changed_lines(diff: list[str]) -> list[str]:
    return [line for line in diff if line[:1] in "+-" and line[:3] not in ("+++", "---")]


# ---------- pure: documents, CI, sync timing ----------


def test_set_field_changes_one_field_and_nothing_else() -> None:
    doc = {"spec": {"trafficPolicy": {"connectionPool": {"tcp": {"maxConnections": 20}, "http": {"x": 10}}}}}
    out = set_field(doc, spec_field(MC), "200")
    assert get_field(out, spec_field(MC)) == "200"
    assert out["spec"]["trafficPolicy"]["connectionPool"]["http"] == {"x": 10}
    assert get_field(doc, spec_field(MC)) == "20"  # the input is not mutated


def test_ci_rejects_a_zero_pool_limit_and_a_broken_document() -> None:
    good = set_field(
        {"apiVersion": "v1", "kind": "DestinationRule", "metadata": {"name": "x"}}, "spec." + MC, "200"
    )
    assert ci_errors(good, SAFETY.value_rules) == []
    zero = set_field(good, spec_field(MC), "0")
    assert any("below the minimum" in e for e in ci_errors(zero, SAFETY.value_rules))
    assert any("metadata" in e for e in ci_errors({"spec": {}}, SAFETY.value_rules))


def test_sync_plan_owner_rules() -> None:
    at = datetime(2026, 12, 2, 20, 5, tzinfo=UTC)
    path = "destinationrules/ledger-service.yaml"
    assert sync_plan([], "infra/mesh", path, at, 30).due_at == at
    [argo] = fixture_context.controllers(variant("revert-conflict")["context"])
    assert sync_plan([argo], "infra/mesh", path, at, 30).due_at == at + timedelta(seconds=30)
    [flux] = fixture_context.controllers(variant("flux-slow")["context"])
    both = sync_plan([argo, flux], "infra/mesh", path, at, 30)
    assert both.due_at == at + timedelta(minutes=10) and both.controller == flux.name  # slowest owner decides


# ---------- adapter: the saga on each variant's own data ----------


def test_revert_conflict_pr_touches_only_the_target_field_and_keeps_the_emergency_change(tmp_path) -> None:
    raw = variant("revert-conflict")
    git, world, clock = saga(tmp_path, raw)
    emergency = next(e for e in raw["change_events"] if (e.get("message") or "").startswith("EMERGENCY"))
    assert emergency["field"] == PENDING
    result = git.apply(cmd())
    assert result.ok and result.pending and result.before == "20"
    [pr] = git.pull_requests(RUN)
    assert pr.status == "merged" and pr.steps == ["open_pr", "ci", "approve", "merge"]
    lines = changed_lines(pr.diff)
    assert len(lines) == 2 and all("maxConnections" in line for line in lines)
    repo = git.repo(RUN, pr.repo)
    on_main = yaml.safe_load(repo.tree(repo.head())[pr.path])
    assert get_field(on_main, spec_field(MC)) == "200"
    assert get_field(on_main, spec_field(PENDING)) == str(emergency["current"])  # EMERGENCY value kept
    assert world.read(RUN, TARGET, MC) == "20"  # merged, not yet live
    assert git.sync(RUN, pr.idempotency_key, clock.at) is None
    assert git.sync(RUN, pr.idempotency_key, pr.sync_due_at).ok
    assert world.read(RUN, TARGET, MC) == "200"


def test_same_key_twice_is_one_pr(tmp_path) -> None:
    git, _, _ = saga(tmp_path, variant("revert-conflict"))
    first, again = git.apply(cmd()), git.apply(cmd())
    assert (first.handle, again.handle, again.replayed) == ("PR-0001", "PR-0001", True)
    assert len(git.pull_requests(RUN)) == 1


def test_ci_rejects_zero_and_the_saga_compensates(tmp_path) -> None:
    git, world, _ = saga(tmp_path, variant("revert-conflict"))
    repo = git.repo(RUN, "infra/mesh")
    head = repo.head()
    result = git.apply(cmd(to="0"))
    assert not result.ok and "CI rejected" in (result.error or "") and "compensated" in result.error
    [pr] = git.pull_requests(RUN)
    assert pr.status == "closed" and any("below the minimum" in e for e in pr.ci_report)
    assert any("closed" in n and pr.branch in n for n in pr.notes)
    assert repo.head() == head and pr.branch not in json.loads((repo.root / "refs.json").read_text())
    assert world.read(RUN, TARGET, MC) == "20"


def test_compensation_runs_the_steps_in_reverse(tmp_path) -> None:
    git, world, _ = saga(tmp_path, variant("revert-conflict"))
    git.apply(cmd())
    [pr] = git.pull_requests(RUN)
    git.sync(RUN, pr.idempotency_key, pr.sync_due_at)
    assert world.read(RUN, TARGET, MC) == "200"
    assert git.compensate(cmd()).ok
    [pr] = git.pull_requests(RUN)
    undo = [n.split(":")[0] for n in pr.notes if n.startswith("undo")]
    assert undo == ["undo sync", "undo merge", "undo open"]
    assert pr.status == "reverted" and world.read(RUN, TARGET, MC) == "20"
    repo = git.repo(RUN, pr.repo)
    on_main = yaml.safe_load(repo.tree(repo.head())[pr.path])
    assert get_field(on_main, spec_field(MC)) == "20"  # previous revision re-applied
    assert "re-apply previous revision" in repo.log()[0]["message"]
    assert git.compensate(cmd()).ok  # compensating twice changes nothing more


def test_sync_window_holds_the_merge_until_the_window_end_without_refusing(tmp_path) -> None:
    raw = variant("sync-window")
    git, world, clock = saga(tmp_path, raw)
    result = git.apply(cmd())
    assert result.ok  # not refused
    [pr] = git.pull_requests(RUN)
    [argo] = fixture_context.controllers(raw["context"])
    from chabagan.domain.remediation.gitops import active_deny_end

    end = active_deny_end(argo, clock.at)
    assert end is not None and pr.sync_due_at == end
    assert "deny sync window" in pr.sync_reason and "not refused" in pr.sync_reason
    assert git.sync(RUN, pr.idempotency_key, end - timedelta(seconds=1)) is None
    assert git.sync(RUN, pr.idempotency_key, end).ok and world.read(RUN, TARGET, MC) == "200"


def test_flux_slow_pr_syncs_on_the_flux_interval(tmp_path) -> None:
    raw = variant("flux-slow")
    git, world, clock = saga(tmp_path, raw)
    [flux] = fixture_context.controllers(raw["context"])
    git.apply(cmd())
    [pr] = git.pull_requests(RUN)
    assert pr.sync_due_at == clock.at + timedelta(seconds=flux.interval_seconds)
    assert "Flux" in pr.sync_reason


# ---------- guards on the variants: out-of-band refused, PR path allowed ----------


def _controller(raw: dict, at: datetime) -> Controller:
    from chabagan.domain.remediation.gitops import active_deny_end

    [c] = fixture_context.controllers(raw["context"])
    return Controller(
        c.name,
        "flux" if c.kind == "flux" else "argocd",
        owns_target=True,
        self_heal=bool(c.self_heal) or c.kind == "flux",
        revert_within_seconds=30,
        interval_seconds=c.interval_seconds,
        deny_window_ends=active_deny_end(c, at),
    )


def _actions(adapter: str):
    from chabagan.domain.safety import Mechanism, PlanInput, build_actions

    inp = PlanInput(
        mechanism=Mechanism.POOL_LIMIT_LOWERED,
        service="payments-api",
        target=TARGET,
        target_service="ledger-service",
        changes=[(MC, "200", "20")],
        remediation_adapter=adapter,
    )
    return build_actions(inp, SAFETY)[0]


def _ctx(raw: dict) -> GuardContext:
    from chabagan.domain.safety import AutonomyLevel

    at = datetime.fromisoformat(raw["window"]["end"]).astimezone(UTC)
    return GuardContext(at, SAFETY, None, [_controller(raw, at)], AutonomyLevel.L3, [])


def test_flux_slow_refuses_out_of_band_and_allows_the_pr_path() -> None:
    ctx = _ctx(variant("flux-slow"))
    out = SelfHealOwner().check(_actions("simulated_cluster"), ctx)
    assert out.outcome == "refuse" and "Flux" in out.reason and "revert" in out.reason
    pr = _actions("git_pr")
    assert pr.type == "open_revert_pr" and SelfHealOwner().check(pr, ctx).outcome == "pass"


def test_sync_window_holds_the_pr_and_never_refuses() -> None:
    ctx = _ctx(variant("sync-window"))
    verdict = SyncWindow().check(_actions("git_pr"), ctx)
    assert verdict.outcome == "hold" and "window end" in verdict.reason


# ---------- dispatcher -> awaiting_sync -> GitOpsSync -> VERIFYING ----------


def _incident(factory, clock, adapter: str = "git_pr"):
    incidents = IncidentService(factory, clock)
    plans = PlanService(factory, clock, SAFETY, AutonomyPolicy())
    iid = incidents.report_detection(Detection(RUN, "payments-api", "burn", "g", None, {}, "SEV-1", "x", []))
    incidents.propose_attribution(iid, Att(), "analysis")
    plan = plans.propose(
        iid,
        mechanism="pool_limit_lowered",
        target=TARGET,
        target_service="ledger-service",
        changes=[(MC, "200", "20")],
        remediation_adapter=adapter,
        actor="planner",
        role="system",
    )
    assert plan.primary.type == "open_revert_pr"
    plans.decide(
        plan.id, None, "approved", plan.primary.args_hash, actor="demo-sre", role="sre_oncall", rationale="ok"
    )
    return iid, plan.primary.id, incidents, ActionExecutor(factory, clock)


@pytest.mark.parametrize("name", ["revert-conflict", "sync-window", "flux-slow"])
def test_merge_waits_for_sync_then_the_incident_moves_to_verifying(tmp_path, name) -> None:
    raw = variant(name)
    git, world, clock = saga(tmp_path, raw)
    factory = InMemoryUnitOfWork.factory()
    remediation = RoutedRemediation(SimulatedCluster(world), git)
    iid, act, incidents, ex = _incident(factory, clock)
    ex.execute(iid, act, "k-1", actor="demo-sre", role="sre_oncall")
    assert Dispatcher(factory, remediation, clock).run_once() == 1
    [execution] = ex.executions(iid)
    assert execution.status == "awaiting_sync" and incidents.get(iid)["status"] == "EXECUTING"
    sync = GitOpsSync(factory, remediation, clock)
    assert sync.run_once() == 0  # not due yet
    sync.run_once()
    types = [e.event_type for e in incidents.history(iid)]
    assert EventType.PR_MERGED in types
    assert types.count(EventType.SYNC_SKIPPED) == (1 if name == "sync-window" else 0)  # once, not per pass
    [pr] = git.pull_requests(RUN)
    clock.at = pr.sync_due_at
    assert sync.run_once() == 1
    assert incidents.get(iid)["status"] == "VERIFYING" and world.read(RUN, TARGET, MC) == "200"
    [execution] = ex.executions(iid)
    assert execution.status == "applied" and execution.applied_at == pr.sync_due_at
    assert EventType.SYNC_CONFIRMED in [e.event_type for e in incidents.history(iid)]
    assert sync.run_once() == 0


def test_ci_is_a_second_line_after_the_value_guard(tmp_path) -> None:
    """The safety chain's value rule refuses a 0 revert before a PR exists; CI still rejects one that
    reaches Git another way, and the routed adapter reports it so the dispatcher records pr_ci_failed."""
    git, world, _ = saga(tmp_path, variant("revert-conflict"))
    remediation = RoutedRemediation(SimulatedCluster(world), git)
    result = remediation.apply(cmd(to="0", key="bad"))
    assert not result.ok and result.handle == "PR-0001" and "CI rejected" in (result.error or "")
    assert git.pull_requests(RUN)[0].status == "closed" and world.read(RUN, TARGET, MC) == "20"


def test_routed_remediation_sends_only_pr_actions_to_git(tmp_path) -> None:
    git, world, _ = saga(tmp_path, variant("revert-conflict"))
    routed = RoutedRemediation(SimulatedCluster(world), git)
    out_of_band = RemediationCommand(RUN, "ACT-2", "oob:" + MC, "set_field", TARGET, MC, "20", "150")
    assert routed.apply(out_of_band).ok and world.read(RUN, TARGET, MC) == "150"
    assert git.pull_requests(RUN) == []


# ---------- wiring: config swap and world routes ----------


def test_config_swap_and_world_routes(tmp_path) -> None:
    import shutil

    from fastapi.testclient import TestClient

    from chabagan.adapters.config.settings import Settings
    from chabagan.entrypoints.api.app import create_app
    from chabagan.entrypoints.wiring import build
    from chabagan.entrypoints.wiring.analysis import container_dep

    def container(config: Path):
        return build(
            Settings(
                _env_file=None,
                database_url="memory://",
                config_dir=str(config),
                fixtures_dir=str(ROOT / "fixtures"),
            )
        )

    assert container(ROOT / "config").get("remediation_default") == "simulated_cluster"
    swapped = tmp_path / "config"
    shutil.copytree(ROOT / "config", swapped)
    platform = yaml.safe_load((swapped / "platform.yaml").read_text())
    platform["remediation"]["adapter"] = "git_pr"  # the R11 S3 swap: one line of config
    (swapped / "platform.yaml").write_text(yaml.safe_dump(platform))
    c = container(swapped)
    app = create_app(container=c)
    app.dependency_overrides[container_dep] = lambda: c
    client = TestClient(app)
    sre = {"X-Actor": "demo-sre", "X-Role": "sre_oncall"}
    run = client.post(
        "/runs", json={"scenario": "gitops-sync-window", "reading": "variant"}, headers=sre
    ).json()
    world = client.get(f"/world/{run['id']}", headers=sre).json()
    assert world["remediation_default"] == "git_pr" and world["controllers"]
    assert world["live"]
    assert client.get(f"/world/{run['id']}/pull-requests", headers=sre).json() == []
    assert client.get("/world/RUN-9999", headers=sre).status_code == 404
    assert client.get("/world/RUN-9999/pull-requests", headers=sre).status_code == 404
