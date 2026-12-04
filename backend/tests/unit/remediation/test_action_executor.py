"""ActionExecutor (R4 S1): ET-51…ET-55, ET-63 on the in-memory and PostgreSQL unit of work."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from chabagan.adapters.persistence.memory.uow import InMemoryUnitOfWork
from chabagan.application.ports.events import StoreUnavailable
from chabagan.application.ports.incidents import Detection
from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.actions import ActionExecutor
from chabagan.application.usecases.decision.incidents import IncidentService
from chabagan.application.usecases.decision.plans import AutonomyPolicy, PlanService, TargetFacts
from chabagan.domain.safety import LastChange, SafetyConfig
from chabagan.domain.shared.errors import (
    ApprovalMissing,
    IdempotencyKeyReused,
    InvalidTransition,
    NotFound,
    RecentHumanChange,
    RefusedByGuard,
    ValidationFailed,
)
from chabagan.domain.shared.events import EventType

ROOT = Path(__file__).resolve().parents[4]
T0 = datetime(2026, 12, 2, 20, 5, tzinfo=UTC)
FIELD = "trafficPolicy.connectionPool.tcp.maxConnections"


class Clock:
    def now(self, run_id: str | None = None) -> datetime:
        return T0


class Facts:
    def __init__(self, minutes: int | None) -> None:
        self.minutes = minutes

    def facts(self, run_id, action):
        if self.minutes is None:
            return TargetFacts()
        return TargetFacts(
            LastChange("dev@company.example", "human", T0 - timedelta(minutes=self.minutes), "tune")
        )


class Ch:
    def __init__(self, f, p, c):
        self.field, self.previous, self.current = f, p, c


class RO:
    def __init__(self, c):
        self.candidate, self.reason = c, "no"


class Att:
    def __init__(self):
        self.id, self.object_name = "ATT-0001", "ledger"
        self.changes, self.ruled_out = [Ch(FIELD, "200", "20")], [RO("other")]


@pytest.fixture(params=["memory", pytest.param("sql", marks=pytest.mark.integration)])
def uow_factory(request) -> Iterator[Callable[[], UnitOfWork]]:
    if request.param == "memory":
        yield InMemoryUnitOfWork.factory()
        return
    from chabagan.adapters.persistence.sqlalchemy.uow import SqlUnitOfWork
    from tests.integration.sql_db import clean, db_engine

    clean()
    yield SqlUnitOfWork.factory(db_engine())


def setup(uow_factory, previous="200", minutes=None, approve=True):
    config = SafetyConfig.from_mapping(yaml.safe_load((ROOT / "config" / "safety.yaml").read_text()))
    incidents = IncidentService(uow_factory, Clock())
    plans = PlanService(uow_factory, Clock(), config, AutonomyPolicy(), facts=Facts(minutes))
    iid = incidents.report_detection(
        Detection("RUN-0001", "payments-api", "burn", "g", None, {}, "SEV-1", "x", [])
    )
    incidents.propose_attribution(iid, Att(), "analysis")
    plan = plans.propose(
        iid,
        mechanism="pool_limit_lowered",
        target="DestinationRule/ledger-service",
        target_service="ledger-service",
        changes=[(FIELD, previous, "20")],
        actor="planner",
        role="system",
    )
    if approve and plan.status == "awaiting_approval":
        plans.decide(
            plan.id,
            None,
            "approved",
            plan.primary.args_hash,
            actor="demo-sre",
            role="sre_oncall",
            rationale="ok",
        )
    return iid, plan.primary.id, incidents, ActionExecutor(uow_factory, Clock())


def run(ex: ActionExecutor, iid: str, act: str, key: str, body=None):
    return ex.execute(iid, act, key, actor="demo-sre", role="sre_oncall", body=body)


def test_et51_same_key_twice_one_effect_two_records(uow_factory) -> None:
    iid, act, incidents, ex = setup(uow_factory)
    first = run(ex, iid, act, "k-1")
    again = run(ex, iid, act, "k-1")
    assert (first.status_code, again.status_code) == (202, 200)
    assert again.body == first.body and first.body["execution_id"] == "EXE-0001"
    assert len(ex.executions(iid)) == 1
    with uow_factory() as uow:
        assert len(uow.outbox.claim("w", 10)) == 1
    assert incidents.history(iid)[-1].event_type is EventType.ACTION_REPLAYED


def test_et52_same_key_different_body_is_422(uow_factory) -> None:
    iid, act, _, ex = setup(uow_factory)
    run(ex, iid, act, "k-1")
    with pytest.raises(IdempotencyKeyReused):
        run(ex, iid, act, "k-1", body={"action_id": act, "note": "different"})


def test_et53_concurrent_identical_requests_one_effect(uow_factory) -> None:
    iid, act, _, ex = setup(uow_factory)
    codes: list[int] = []

    def go() -> None:
        codes.append(run(ex, iid, act, "k-par").status_code)

    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [200, 200, 200, 202]
    assert len(ex.executions(iid)) == 1


def test_et54_replay_after_incident_moved_on(uow_factory) -> None:
    iid, act, incidents, ex = setup(uow_factory)
    run(ex, iid, act, "k-1")
    with uow_factory() as uow:  # the worker applied it: EXECUTING -> VERIFYING
        from chabagan.domain.lifecycle import Incident, Stamp

        inc = Incident.from_history(uow.events.load(iid))
        v = inc.version
        inc.mark_executed(action_id=act, by=Stamp("worker", "system", T0))
        uow.events.append(iid, list(inc.pending_events), expected_version=v)
        uow.projection.update(inc)
    assert run(ex, iid, act, "k-1").status_code == 200
    with pytest.raises(InvalidTransition):
        run(ex, iid, act, "k-new")


def test_et55_the_409s_are_distinguishable(uow_factory) -> None:
    iid, act, _, ex = setup(uow_factory, minutes=10, approve=False)
    with pytest.raises(RecentHumanChange) as recent:
        run(ex, iid, act, "k-1")
    assert "dev@company.example" in recent.value.message
    iid2, act2, _, ex2 = setup_second(uow_factory)
    with pytest.raises(ApprovalMissing):
        run(ex2, iid2, act2, "k-2")


def setup_second(uow_factory):
    # another run, no human change, not approved -> plain APPROVAL_MISSING
    config = SafetyConfig.from_mapping(yaml.safe_load((ROOT / "config" / "safety.yaml").read_text()))
    incidents = IncidentService(uow_factory, Clock())
    plans = PlanService(uow_factory, Clock(), config, AutonomyPolicy(), facts=Facts(None))
    iid = incidents.report_detection(
        Detection("RUN-0002", "payments-api", "burn", "g", None, {}, "SEV-1", "x", [])
    )
    incidents.propose_attribution(iid, Att(), "analysis")
    plan = plans.propose(
        iid,
        mechanism="pool_limit_lowered",
        target="DestinationRule/ledger-service",
        target_service="ledger-service",
        changes=[(FIELD, "200", "20")],
        actor="p",
        role="system",
    )
    return iid, plan.primary.id, incidents, ActionExecutor(uow_factory, Clock())


def test_et55_refused_by_guard(uow_factory) -> None:
    iid, act, _, ex = setup(uow_factory, previous="0", approve=False)
    with pytest.raises(RefusedByGuard) as refused:
        run(ex, iid, act, "k-1")
    assert "value_sanity" in refused.value.message


def test_unknown_ids_and_missing_key(uow_factory) -> None:
    iid, act, _, ex = setup(uow_factory)
    with pytest.raises(NotFound):
        run(ex, "INC-9999", act, "k")
    with pytest.raises(NotFound):
        run(ex, iid, "ACT-9999", "k")
    with pytest.raises(ValidationFailed):
        run(ex, iid, act, " ")


def test_et63_audit_store_down_refuses_and_changes_nothing() -> None:
    factory = InMemoryUnitOfWork.factory()
    iid, act, _, ex = setup(factory)
    with factory() as uow:
        uow.events.available = False
    with pytest.raises(StoreUnavailable):
        run(ex, iid, act, "k-1")
    with factory() as uow:
        uow.events.available = True
        assert uow.idempotency.get("k-1") is None
        assert uow.executions.by_key("k-1") is None
