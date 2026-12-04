"""What Yeaser's loops send to IncidentService (object_kind, UNATTRIBUTED), on memory and PostgreSQL."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from types import SimpleNamespace

import pytest

from chabagan.adapters.persistence.memory.uow import InMemoryUnitOfWork
from chabagan.application.ports.incidents import Detection
from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.incidents import IncidentService
from chabagan.domain.impact.severity import SeverityDecision
from tests.unit.remediation.test_action_executor import Clock


@pytest.fixture(params=["memory", pytest.param("sql", marks=pytest.mark.integration)])
def service(request) -> Iterator[IncidentService]:
    factory: Callable[[], UnitOfWork]
    if request.param == "memory":
        factory = InMemoryUnitOfWork.factory()
    else:
        from chabagan.adapters.persistence.sqlalchemy.uow import SqlUnitOfWork
        from tests.integration.sql_db import clean, db_engine

        clean()
        factory = SqlUnitOfWork.factory(db_engine())
    yield IncidentService(factory, Clock())


def opened(svc: IncidentService) -> str:
    return svc.report_detection(
        Detection("RUN-0001", "payments-api", "burn", "g", None, {}, "SEV-1", "x", [])
    )


def attribution(kind: str | None = "DestinationRule") -> SimpleNamespace:
    return SimpleNamespace(
        id="ATT-0001",
        object_kind=kind,
        object_name="ledger-service",
        changes=[SimpleNamespace(field="trafficPolicy.connectionPool.tcp.maxConnections", current="20")],
        ruled_out=[SimpleNamespace(candidate="notification-config")],
    )


def test_attribution_keeps_object_kind(service: IncidentService) -> None:
    iid = opened(service)
    assert service.propose_attribution(iid, attribution(), actor="analysis") == "ATT-0001"
    [event] = [e for e in service.record_history(iid) if e.event_type.value == "cause_attributed"]
    assert (event.payload["object_kind"], event.payload["object_name"]) == (
        "DestinationRule",
        "ledger-service",
    )


def test_unattributed_is_accepted_and_the_measured_level_is_kept(service: IncidentService) -> None:
    iid = opened(service)
    service.decline_attribution(iid, "no spans, no logs, history rewritten", ["spans", "logs"], "analysis")
    decision = SeverityDecision("UNATTRIBUTED", "evidence insufficient", impact_severity="SEV-1")
    service.record_impact(iid, {"users": 1200}, decision, actor="analysis")
    row = service.get(iid)
    assert (row["severity"], row["impact_severity"], row["status"]) == (
        "UNATTRIBUTED",
        "SEV-1",
        "NEEDS_REVIEW",
    )


def test_measured_level_fills_impact_severity(service: IncidentService) -> None:
    iid = opened(service)
    service.propose_attribution(iid, attribution(kind=None), actor="analysis")
    service.record_impact(iid, {}, SeverityDecision("SEV-2", "measured: 2.1% of users"), actor="analysis")
    row = service.get(iid)
    assert (row["severity"], row["impact_severity"]) == ("SEV-2", "SEV-2")


def test_incident_command_is_the_incident_service_and_a_test_may_replace_it() -> None:
    from chabagan.adapters.config.settings import Settings
    from chabagan.entrypoints.wiring import Container, build

    c = build(Settings(database_url="memory://"))
    assert c.get("incident_command") is c.get("incident_service")
    swapped = build(Settings(database_url="memory://"))
    swapped.provide("incident_command", lambda c: c.get("incident_sink_fallback"))  # what a test may do
    assert swapped.get("incident_command") is swapped.get("incident_sink_fallback")
    plain = Container()
    plain.provide("x", lambda c: 1)
    with pytest.raises(ValueError, match="registered twice"):
        plain.provide("x", lambda c: 2)
