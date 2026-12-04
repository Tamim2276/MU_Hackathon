"""Dispatcher + simulated cluster (R4 S2/S3): apply once, replay, crash safety (ET-56), compensation."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest

from chabagan.adapters.persistence.memory.uow import InMemoryUnitOfWork
from chabagan.adapters.persistence.memory.world import InMemoryWorldState
from chabagan.adapters.remediation.simulated_cluster import SimulatedCluster
from chabagan.application.ports.remediation import RemediationCommand, RemediationResult
from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.dispatch import Dispatcher
from chabagan.domain.shared.events import EventType
from tests.unit.remediation.test_action_executor import FIELD, T0, Clock, run, setup

TARGET = "DestinationRule/ledger-service"


@pytest.fixture(params=["memory", pytest.param("sql", marks=pytest.mark.integration)])
def env(request) -> Iterator[tuple[Callable[[], UnitOfWork], object]]:
    if request.param == "memory":
        yield InMemoryUnitOfWork.factory(), InMemoryWorldState()
        return
    from chabagan.adapters.persistence.sqlalchemy.base import make_session_factory
    from chabagan.adapters.persistence.sqlalchemy.repo_world import SqlWorldState
    from chabagan.adapters.persistence.sqlalchemy.uow import SqlUnitOfWork
    from tests.integration.sql_db import clean, db_engine

    clean()
    yield SqlUnitOfWork.factory(db_engine()), SqlWorldState(make_session_factory(db_engine()))


def seeded(env):
    factory, world = env
    world.seed("RUN-0001", [(TARGET, FIELD, "20")])
    iid, act, incidents, ex = setup(factory)
    return factory, world, iid, act, incidents, ex, Dispatcher(factory, SimulatedCluster(world), Clock())


def test_dispatch_applies_once_and_replay_returns_the_outcome(env) -> None:
    factory, world, iid, act, incidents, ex, dispatcher = seeded(env)
    run(ex, iid, act, "k-1")
    assert dispatcher.run_once() == 1
    assert world.read("RUN-0001", TARGET, FIELD) == "200"
    assert incidents.get(iid)["status"] == "VERIFYING"
    [execution] = ex.executions(iid)
    assert (execution.status, execution.before_value, execution.after_value) == (
        "applied",
        "maxConnections=20",
        "maxConnections=200",
    )
    replay = run(ex, iid, act, "k-1")
    assert (replay.status_code, replay.body["status"]) == (200, "applied")
    types = [e.event_type for e in incidents.history(iid)]
    assert EventType.ACTION_EXECUTED in types and types[-1] is EventType.ACTION_REPLAYED
    assert dispatcher.run_once() == 0


def test_et56_crash_after_apply_before_done_no_second_effect(env) -> None:
    factory, world, iid, act, incidents, ex, _ = seeded(env)
    run(ex, iid, act, "k-1")

    class Crash(Exception):
        pass

    class CrashAfterApply(SimulatedCluster):
        def apply(self, cmd: RemediationCommand) -> RemediationResult:
            super().apply(cmd)
            raise Crash("worker killed after the effect, before done")

    with factory() as uow:
        [msg] = uow.outbox.claim("worker-1", 1)
    with pytest.raises(Crash):
        cmd = RemediationCommand("RUN-0001", act, "k-1:" + FIELD, "set_field", TARGET, FIELD, "20", "200")
        CrashAfterApply(world).apply(cmd)
    assert world.read("RUN-0001", TARGET, FIELD) == "200"
    writes_before = getattr(world, "writes", None)

    # the claimed message is never marked done; after the lease it is dispatched again
    with factory() as uow:
        uow.outbox.fail(msg.id, "worker died", retry_in_seconds=0)
    dispatcher = Dispatcher(factory, SimulatedCluster(world), Clock())
    assert dispatcher.run_once() == 1
    assert world.read("RUN-0001", TARGET, FIELD) == "200"
    if writes_before is not None:
        assert world.writes == writes_before  # the re-dispatch made no second write
    [execution] = ex.executions(iid)
    assert execution.status == "applied"


def test_failure_compensates_and_escalates(env) -> None:
    factory, world, iid, act, incidents, ex, _ = seeded(env)
    run(ex, iid, act, "k-1")

    class Broken(SimulatedCluster):
        def apply(self, cmd: RemediationCommand) -> RemediationResult:
            return RemediationResult(ok=False, before=None, after=None, error="admission webhook denied")

    Dispatcher(factory, Broken(world), Clock()).run_once()
    row = incidents.get(iid)
    assert row["status"] == "ESCALATED" and "admission webhook denied" in row["escalation_reasons"][-1]
    assert ex.executions(iid)[0].status == "failed"
    assert EventType.ACTION_FAILED in [e.event_type for e in incidents.history(iid)]
    assert world.read("RUN-0001", TARGET, FIELD) == "20"


def test_simulated_cluster_compensate_restores_before() -> None:
    world = InMemoryWorldState()
    world.seed("R", [(TARGET, FIELD, "20")])
    cluster = SimulatedCluster(world)
    cmd = RemediationCommand("R", "ACT-1", "k:1", "set_field", TARGET, FIELD, "20", "200")
    assert cluster.apply(cmd).after == "200"
    assert cluster.apply(cmd).replayed is True and world.writes == 1
    assert cluster.compensate(cmd).after == "20" and world.read("R", TARGET, FIELD) == "20"


def test_outbox_lease_lets_another_worker_retake_a_stuck_message() -> None:
    from chabagan.adapters.persistence.memory.outbox import InMemoryOutbox

    clock = type("C", (), {"t": T0, "__call__": lambda self: self.t})()
    outbox = InMemoryOutbox(now=clock)
    outbox.enqueue("execute", "k", {})
    outbox.enqueue("notify", "n", {})
    assert [m.key for m in outbox.claim("w1", 5, frozenset({"execute"}))] == ["k"]
    assert outbox.claim("w2", 5, frozenset({"execute"})) == []
    clock.t = T0 + timedelta(seconds=61)
    assert [m.key for m in outbox.claim("w2", 5, frozenset({"execute"}))] == ["k"]
