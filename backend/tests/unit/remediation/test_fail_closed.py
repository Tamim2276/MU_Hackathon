"""Fail-closed (R4 S5, 14C-2, ET-63): audit store down -> 503 READ_ONLY_MODE, status flag, reads work."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from chabagan.adapters.config.settings import Settings
from chabagan.adapters.persistence.fault import audit_store_down
from chabagan.application.ports.events import StoreUnavailable
from chabagan.application.usecases.decision.actions import ActionExecutor
from chabagan.application.usecases.decision.status import DecisionStatus
from chabagan.entrypoints.api.app import create_app
from chabagan.entrypoints.wiring import Container, decision
from tests.unit.remediation.test_action_executor import Clock, run, setup

SRE = {"X-Actor": "demo-sre", "X-Role": "sre_oncall"}


def test_et63_executor_refuses_and_nothing_is_queued(uow_factory) -> None:
    iid, act, incidents, _ = setup(uow_factory)
    down = audit_store_down(uow_factory)
    with pytest.raises(StoreUnavailable):
        run(ActionExecutor(down, Clock()), iid, act, "k-1")
    with uow_factory() as uow:
        assert uow.outbox.backlog()[0] == 0 and uow.executions.for_context(iid) == []
    assert incidents.get(iid)["status"] == "EXECUTING"  # reads still work


def test_status_flags_report_read_only_and_the_queue(uow_factory) -> None:
    iid, act, _, ex = setup(uow_factory)
    healthy = DecisionStatus(uow_factory).flags()
    assert (healthy["event_store_writable"], healthy["read_only"], healthy["outbox"]["depth"]) == (
        True,
        False,
        0,
    )
    run(ex, iid, act, "k-1")
    assert DecisionStatus(uow_factory).flags()["outbox"]["depth"] == 1
    flags = DecisionStatus(audit_store_down(uow_factory)).flags()
    assert flags["read_only"] is True and "FAULT_AUDIT_STORE_DOWN" in flags["read_only_reason"]


def test_et63_api_fault_flag_gives_503_and_history_stays_readable() -> None:
    c = Container()
    decision.register(c, Settings(database_url="memory://", fault_audit_store_down=True))
    iid, act, _, _ = setup(c.get("uow_factory").inner)  # the incident was opened before the outage
    client = TestClient(create_app(container=c))
    res = client.post(
        f"/incidents/{iid}/actions", json={"action_id": act}, headers={**SRE, "Idempotency-Key": "k-1"}
    )
    assert res.status_code == 503 and res.json()["error"] == "READ_ONLY_MODE"
    assert client.get(f"/incidents/{iid}", headers=SRE).status_code == 200
    assert client.get(f"/history/{iid}", headers=SRE).status_code == 200
    assert c.get("decision_status").flags()["read_only"] is True


def test_no_fault_flag_means_writable() -> None:
    c = Container()
    decision.register(c, Settings(database_url="memory://"))
    assert c.get("decision_status").flags()["read_only"] is False


def test_decision_clock_falls_back_to_wall_time_for_an_unknown_run() -> None:
    from chabagan.entrypoints.wiring.decision import ScenarioOrWallClock

    class Scenario:
        def now(self, run_id=None):
            raise KeyError(f"unknown run {run_id}")

    assert ScenarioOrWallClock(Scenario()).now("RUN-404").tzinfo is not None
