"""Verifier (R5 S1, plan 4.13): recovered, H (worse), M (symptom persists), revert, attempts limit."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from chabagan.adapters.remediation.simulated_cluster import SimulatedCluster
from chabagan.application.usecases.decision.actions import ActionExecutor
from chabagan.application.usecases.decision.dispatch import Dispatcher
from chabagan.application.usecases.decision.plans import AutonomyPolicy, PlanService
from chabagan.application.usecases.decision.verify import Verifier
from chabagan.domain.remediation.verification import Reading, VerificationConfig, judge
from chabagan.domain.safety import AutonomyLevel, SafetyConfig
from chabagan.domain.shared.errors import NotFound
from chabagan.domain.shared.events import EventType
from tests.unit.remediation.test_action_executor import FIELD, T0, Clock, run
from tests.unit.remediation.test_dispatcher import TARGET, seeded

ROOT = Path(__file__).resolve().parents[4]
CONFIG = SafetyConfig.from_mapping(yaml.safe_load((ROOT / "config" / "safety.yaml").read_text()))
CFG = VerificationConfig.from_mapping(CONFIG.verification, CONFIG.max_remediation_attempts)


class MovingClock:
    def __init__(self) -> None:
        self.at = T0

    def now(self, run_id: str | None = None) -> datetime:
        return self.at


class Snapshot:
    def __init__(self, burn: float | None) -> None:
        self.no_data = burn is None
        self.single_window_burn = {"window": "5m", "burn": burn}


class Burns:
    """Short-window burn by scenario time; `fn(seconds after T0)`."""

    def __init__(self, fn) -> None:
        self.fn = fn
        self.unknown = False

    def evaluate(self, run_id: str, service: str, at: datetime | None = None) -> Snapshot:
        if self.unknown:
            raise NotFound("run", run_id)
        return Snapshot(self.fn((at - T0).total_seconds()))


def verifying(env, burns: Burns):
    """Incident VERIFYING: the revert maxConnections 20 -> 200 was applied out of band at T0."""
    factory, world, iid, act, incidents, ex, dispatcher = seeded(env)
    run(ex, iid, act, "k-1")
    dispatcher.run_once()
    plans = PlanService(factory, Clock(), CONFIG, AutonomyPolicy())
    clock = MovingClock()
    verifier = Verifier(factory, burns, world, SimulatedCluster(world), plans, CFG, clock)
    return factory, world, iid, incidents, ex, plans, clock, verifier, dispatcher


def types(incidents, iid) -> list[EventType]:
    return [e.event_type for e in incidents.history(iid)]


def test_recovered_after_hold_ticks_then_a_human_closes(env) -> None:
    _, _, iid, incidents, _, _, clock, verifier, _ = verifying(env, Burns(lambda s: 142.0 if s < 10 else 0.4))
    clock.at = T0 + timedelta(seconds=60)  # readings at 0 s (142), 30 s, 60 s: not 3 good ticks yet
    assert verifier.run_once() == {iid: "wait"}
    clock.at = T0 + timedelta(seconds=90)
    assert verifier.run_once() == {iid: "recovered"}
    row = incidents.get(iid)
    assert (row["status"], row["recovery_verified"]) == ("VERIFYING", True)
    assert verifier.run_once() == {}  # verified once; it now waits for a human
    incidents.close(iid, actor="demo-sre", role="sre_oncall", note="error rate back to 0.04%")
    assert incidents.get(iid)["status"] == "RESOLVED"


def test_h_worse_after_the_change_is_compensated_and_escalated(env) -> None:
    _, world, iid, incidents, ex, _, clock, verifier, _ = verifying(
        env, Burns(lambda s: 142.0 if s <= 0 else 900.0)
    )
    clock.at = T0 + timedelta(seconds=30)
    assert verifier.run_once() == {iid: "worse"}
    row = incidents.get(iid)
    assert row["status"] == "ESCALATED" and row["escalation_reasons"][-1].startswith("recovery failed")
    assert world.read("RUN-0001", TARGET, FIELD) == "20"  # our change was undone
    assert ex.executions(iid)[0].status == "compensated"
    assert EventType.ACTION_COMPENSATED in types(incidents, iid)
    assert verifier.run_once() == {}  # no loop


def test_et60_m_cause_removed_symptom_persists_holds_shed_load_and_never_repeats_the_revert(env) -> None:
    _, _, iid, incidents, _, plans, clock, verifier, _ = verifying(env, Burns(lambda s: 142.0))
    clock.at = T0 + timedelta(seconds=CFG.timeout_seconds - 30)
    assert verifier.run_once() == {iid: "wait"}
    clock.at = T0 + timedelta(seconds=CFG.timeout_seconds)
    assert verifier.run_once() == {iid: "symptom_persists"}
    history = incidents.history(iid)
    failed = [e for e in history if e.event_type is EventType.VERIFICATION_FAILED]
    assert failed and failed[0].note == "cause removed, symptom persists"
    newest = plans.for_incident(iid)[-1]
    assert [a.type for a in newest.actions] == ["shed_load", "escalate"]
    assert newest.status == "awaiting_approval" and newest.primary.decision == "hold"  # held at L2
    assert "set_field" not in {a.type for a in newest.actions}  # the same revert is not proposed again
    assert incidents.get(iid)["status"] == "AWAITING_APPROVAL"


def test_et59_no_loop_second_failure_uses_the_last_attempt_and_escalates(env) -> None:
    factory, world, iid, incidents, ex, plans, clock, verifier, dispatcher = verifying(
        env, Burns(lambda s: 142.0)
    )
    clock.at = T0 + timedelta(seconds=CFG.timeout_seconds)
    verifier.run_once()  # attempt 1 failed: held shed_load proposed
    shed = plans.for_incident(iid)[-1]
    plans.decide(shed.id, shed.primary.id, "approved", shed.primary.args_hash,
                 actor="demo-sre", role="sre_oncall", rationale="shed while we look")  # fmt: skip
    run(ActionExecutor(factory, Clock()), iid, shed.primary.id, "k-2")
    dispatcher.run_once()
    assert incidents.get(iid)["status"] == "VERIFYING"
    clock.at = T0 + timedelta(seconds=2 * CFG.timeout_seconds)
    assert verifier.run_once() == {iid: "exhausted"}
    row = incidents.get(iid)
    assert row["status"] == "ESCALATED" and "2 of 2 attempts" in row["escalation_reasons"][-1]
    assert types(incidents, iid).count(EventType.VERIFICATION_FAILED) == 1  # bounded: no third try
    # only the failed attempt is undone; the earlier revert removed the cause, so it stays
    assert world.read("RUN-0001", TARGET, FIELD) == "200"


def test_a_controller_revert_means_not_recovered_and_nothing_untried_escalates(env) -> None:
    factory, world, iid, incidents, ex, _, clock, verifier, _ = verifying(env, Burns(lambda s: 142.0))
    with factory() as uow:  # what the controller simulator does: Git value back, execution reverted
        [execution] = uow.executions.for_context(iid)
        uow.executions.save(replace(execution, status="reverted"))
    world.write("RUN-0001", TARGET, FIELD, "20")
    clock.at = T0 + timedelta(seconds=30)
    assert verifier.run_once() == {iid: "not_recovered"}
    row = incidents.get(iid)
    assert row["status"] == "ESCALATED" and "no untried remediation left" in row["escalation_reasons"][-1]


def test_unknown_run_waits_for_the_next_tick(env) -> None:
    burns = Burns(lambda s: 0.1)
    _, _, iid, incidents, _, _, clock, verifier, _ = verifying(env, burns)
    burns.unknown = True
    clock.at = T0 + timedelta(seconds=90)
    assert verifier.run_once() == {}
    assert incidents.get(iid)["status"] == "VERIFYING"


def test_l3_plan_queues_an_execution_the_dispatcher_can_apply(uow_factory) -> None:
    from chabagan.adapters.persistence.memory.world import InMemoryWorldState
    from chabagan.application.ports.incidents import Detection
    from chabagan.application.usecases.decision.incidents import IncidentService
    from tests.unit.remediation.test_action_executor import Att

    incidents = IncidentService(uow_factory, Clock())
    plans = PlanService(uow_factory, Clock(), CONFIG, AutonomyPolicy(default=AutonomyLevel.L3))
    iid = incidents.report_detection(
        Detection("RUN-0001", "payments-api", "burn", "g", None, {}, "SEV-1", "x", [])
    )
    incidents.propose_attribution(iid, Att(), "analysis")
    plan = plans.propose(iid, mechanism="retries_amplified", target="VirtualService/ledger-service",
                         target_service="ledger-service", changes=[("retries.attempts", "2", "5")],
                         actor="planner", role="system")  # fmt: skip
    assert (plan.status, plan.primary.type) == ("approved", "circuit_break_route")
    with uow_factory() as uow:
        [execution] = uow.executions.for_context(iid)
    assert execution.status == "queued" and execution.action_id == plan.primary.id
    world = InMemoryWorldState()
    assert Dispatcher(uow_factory, SimulatedCluster(world), Clock()).run_once() == 1
    assert incidents.get(iid)["status"] == "VERIFYING"


# ---------- the pure rules ----------


def test_judge_rules() -> None:
    at = T0 + timedelta(seconds=90)
    good = [Reading(T0 + timedelta(seconds=s), 0.5) for s in (30, 60, 90)]
    args = {"baseline": Reading(T0, 142.0), "applied_at": T0, "now": at, "failed_attempts": 0, "cfg": CFG}
    assert judge(cause_removed=True, readings=good, **args).kind == "recovered"
    assert judge(cause_removed=True, readings=good[1:], **args).kind == "wait"  # 2 good ticks only
    assert judge(cause_removed=False, readings=good, **args).kind == "not_recovered"
    assert judge(cause_removed=False, readings=good, **{**args, "failed_attempts": 1}).kind == "exhausted"
    no_data = [Reading(r.at, None) for r in good]
    assert judge(cause_removed=True, readings=no_data, **args).kind == "wait"  # missing is not recovered


def test_wired_in_the_container() -> None:
    from chabagan.adapters.config.settings import Settings
    from chabagan.entrypoints.wiring import build

    assert isinstance(build(Settings(database_url="memory://")).get("verifier"), Verifier)
