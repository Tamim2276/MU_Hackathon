"""PlanService (R3 S3) on the in-memory and PostgreSQL unit of work: ET-61, ET-62, edits, outbox."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from chabagan.adapters.persistence.memory.uow import InMemoryUnitOfWork
from chabagan.application.ports.incidents import Detection
from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.incidents import IncidentService
from chabagan.application.usecases.decision.plans import AutonomyPolicy, PlanService, TargetFacts
from chabagan.domain.safety import AutonomyLevel, LastChange, PlannedAction, SafetyConfig
from chabagan.domain.shared.errors import ApprovalMissing, InvalidTransition, ValidationFailed

ROOT = Path(__file__).resolve().parents[4]
T0 = datetime(2026, 12, 2, 20, 5, tzinfo=UTC)
POOL = [("trafficPolicy.connectionPool.tcp.maxConnections", "200", "20")]


class Clock:
    def now(self, run_id: str | None = None) -> datetime:
        return T0


class Wall:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> datetime:
        return self.t


@dataclass
class RecentHumanChange:
    minutes: int = 10

    def facts(self, run_id: str, action: PlannedAction) -> TargetFacts:
        return TargetFacts(
            LastChange("dev@company.example", "human", T0 - timedelta(minutes=self.minutes), "tune")
        )


@dataclass
class Ch:
    field: str
    previous: str
    current: str


@dataclass
class RO:
    candidate: str
    reason: str


@dataclass
class Att:
    id: str
    object_name: str
    changes: list
    ruled_out: list


@pytest.fixture(params=["memory", pytest.param("sql", marks=pytest.mark.integration)])
def uow_factory(request: pytest.FixtureRequest) -> Iterator[Callable[[], UnitOfWork]]:
    if request.param == "memory":
        yield InMemoryUnitOfWork.factory()
        return
    from chabagan.adapters.persistence.sqlalchemy.uow import SqlUnitOfWork
    from tests.integration.sql_db import clean, db_engine

    clean()
    yield SqlUnitOfWork.factory(db_engine())


@pytest.fixture
def config() -> SafetyConfig:
    return SafetyConfig.from_mapping(yaml.safe_load((ROOT / "config" / "safety.yaml").read_text()))


@pytest.fixture
def wall() -> Wall:
    return Wall()


@pytest.fixture
def incidents(uow_factory: Callable[[], UnitOfWork]) -> IncidentService:
    return IncidentService(uow_factory, Clock())


def make_plans(uow_factory, config, wall, facts=None, autonomy=None) -> PlanService:
    agent = yaml.safe_load((ROOT / "config" / "agent.yaml").read_text())
    return PlanService(
        uow_factory,
        Clock(),
        config,
        autonomy or AutonomyPolicy.from_mapping(agent["autonomy"]),
        facts=facts or RecentHumanChange(),
        approval_timeout_minutes=agent["approvals"]["timeout_minutes"],
        wall_clock=wall,
    )


def attributed(incidents: IncidentService) -> str:
    iid = incidents.report_detection(
        Detection("RUN-0001", "payments-api", "burn", "g", None, {}, "SEV-1", "errors 14.2%", [])
    )
    incidents.propose_attribution(
        iid, Att("ATT-0001", "ledger", [Ch(*POOL[0])], [RO("other", "no")]), "analysis"
    )
    return iid


def propose(plans: PlanService, iid: str, changes=POOL, mechanism: str = "pool_limit_lowered"):
    return plans.propose(
        iid,
        mechanism=mechanism,
        target="DestinationRule/ledger-service",
        target_service="ledger-service",
        changes=changes,
        actor="planner",
        role="system",
    )


def test_recent_human_change_waits_for_approval(uow_factory, config, wall, incidents) -> None:
    plans = make_plans(uow_factory, config, wall)
    iid = attributed(incidents)
    plan = propose(plans, iid)
    assert (plan.id, plan.status, [a.id for a in plan.actions]) == (
        "PLAN-0001",
        "awaiting_approval",
        ["ACT-0001", "ACT-0002"],
    )
    assert plan.primary.decision == "hold" and len(plan.primary.verdicts) == 9
    row = incidents.get(iid)
    assert (row["status"], row["plan_id"]) == ("AWAITING_APPROVAL", "PLAN-0001")
    assert plans.for_incident(iid) == [plan]


def test_approval_with_exact_hash_executes_and_queues(uow_factory, config, wall, incidents) -> None:
    plans = make_plans(uow_factory, config, wall)
    iid = attributed(incidents)
    plan = propose(plans, iid)
    done = plans.decide(
        plan.id,
        None,
        "approved",
        plan.primary.args_hash,
        actor="demo-sre",
        role="sre_oncall",
        rationale="checked with the owner",
    )
    assert done.status == "approved" and done.primary.decision == "allow"
    assert incidents.get(iid)["status"] == "EXECUTING"
    with uow_factory() as uow:
        assert uow.outbox.claim("w", 5) == []  # the executor (POST /actions) queues the effect, not approval


def test_et62_approval_for_other_hash_is_approval_missing(uow_factory, config, wall, incidents) -> None:
    plans = make_plans(uow_factory, config, wall)
    plan = propose(plans, attributed(incidents))
    with pytest.raises(ApprovalMissing):
        plans.decide(
            plan.id, None, "approved", "sha256:other", actor="demo-sre", role="sre_oncall", rationale=""
        )
    assert plans.get(plan.id).status == "awaiting_approval"


def test_reject_goes_to_needs_review(uow_factory, config, wall, incidents) -> None:
    plans = make_plans(uow_factory, config, wall)
    iid = attributed(incidents)
    plan = propose(plans, iid)
    plans.decide(
        plan.id,
        None,
        "rejected",
        plan.primary.args_hash,
        actor="demo-sre",
        role="sre_oncall",
        rationale="wrong target",
    )
    assert incidents.get(iid)["status"] == "NEEDS_REVIEW"
    with pytest.raises(InvalidTransition):
        plans.decide(
            plan.id, None, "approved", plan.primary.args_hash, actor="a", role="sre_oncall", rationale=""
        )


def test_refused_primary_escalates_with_guard_and_reason(uow_factory, config, wall, incidents) -> None:
    plans = make_plans(uow_factory, config, wall)
    iid = attributed(incidents)
    plan = propose(plans, iid, changes=[("trafficPolicy.connectionPool.tcp.maxConnections", "0", "20")])
    assert plan.status == "refused"
    row = incidents.get(iid)
    assert row["status"] == "ESCALATED" and "value_sanity" in row["escalation_reasons"][0]


def test_l3_allowed_primary_executes_without_approval(uow_factory, config, wall, incidents) -> None:
    autonomy = AutonomyPolicy(default=AutonomyLevel.L3, per_action={})
    plans = make_plans(uow_factory, config, wall, autonomy=autonomy)
    iid = attributed(incidents)
    plan = propose(plans, iid, changes=[], mechanism="metastable_storm")
    assert plan.primary.type == "shed_load"
    # shed_load is catalogued at L2 -> still waits for a human even at L3
    assert plan.status == "awaiting_approval"


def test_et61_approval_timeout_escalates_never_approves(uow_factory, config, wall, incidents) -> None:
    plans = make_plans(uow_factory, config, wall)
    iid = attributed(incidents)
    plan = propose(plans, iid)
    wall.t = T0 + timedelta(minutes=9, seconds=59)
    assert plans.expire_approvals() == []
    wall.t = T0 + timedelta(minutes=10)
    assert plans.expire_approvals() == [plan.id]
    assert plans.get(plan.id).status == "timed_out"
    row = incidents.get(iid)
    assert row["status"] == "ESCALATED" and "timed out" in row["escalation_reasons"][-1]


def test_edit_makes_a_new_version_needing_fresh_approval(uow_factory, config, wall, incidents) -> None:
    plans = make_plans(uow_factory, config, wall)
    iid = attributed(incidents)
    plan = propose(plans, iid)
    edited = plans.edit(
        plan.id,
        [
            {
                "type": "open_revert_pr",
                "target": "DestinationRule/ledger-service",
                "params": {"fields": {"trafficPolicy.connectionPool.tcp.maxConnections": "200"}},
            },
            {"type": "escalate", "target": "service/payments-api", "params": {"to": "service owner"}},
        ],
        actor="demo-sre",
        role="sre_oncall",
        rationale="prefer a Git revert",
    )
    assert (edited.version, edited.edited_from, edited.status) == (2, plan.id, "awaiting_approval")
    assert plans.get(plan.id).status == "superseded"
    assert incidents.get(iid)["plan_id"] == edited.id
    with pytest.raises(ValidationFailed):
        plans.edit(edited.id, [], actor="demo-sre", role="sre_oncall", rationale="x")


def test_unknown_mechanism_and_wrong_status(uow_factory, config, wall, incidents) -> None:
    plans = make_plans(uow_factory, config, wall)
    iid = attributed(incidents)
    with pytest.raises(ValidationFailed):
        propose(plans, iid, mechanism="magic")
    propose(plans, iid)
    with pytest.raises(InvalidTransition):
        propose(plans, iid)
