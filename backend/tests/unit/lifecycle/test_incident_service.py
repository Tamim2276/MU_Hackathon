"""The real IncidentCommand (R2 S3), run on the in-memory unit of work and on PostgreSQL."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest

from chabagan.adapters.persistence.memory.uow import InMemoryUnitOfWork
from chabagan.application.ports.incidents import Detection, IncidentCommand
from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.incidents import IncidentService
from chabagan.domain.lifecycle import Incident, IncidentStatus, Stamp
from chabagan.domain.shared.errors import InvalidTransition, NotFound, ValidationFailed, VerificationMissing
from chabagan.domain.shared.events import EventType

S = IncidentStatus
E = EventType
T0 = datetime(2026, 5, 2, 2, 5, tzinfo=UTC)


class ScenarioClock:
    """Same shape as Yeaser's Clock port: now(run_id) -> UTC datetime."""

    def __init__(self) -> None:
        self.t = T0
        self.asked_for: list[str | None] = []

    def now(self, run_id: str | None = None) -> datetime:
        self.asked_for.append(run_id)
        self.t += timedelta(seconds=1)
        return self.t


@dataclass
class Change:
    field: str
    previous: str
    current: str


@dataclass
class RuledOut:
    candidate: str
    reason: str


@dataclass
class Attribution:
    id: str
    object_name: str
    changes: list[Change]
    ruled_out: list[RuledOut] = field(
        default_factory=lambda: [RuledOut("notification-config", "no overflow")]
    )


@dataclass
class Severity:
    level: str
    reason: str


def detection(group_key: str = "payments-api:burn", run_id: str = "RUN-0001") -> Detection:
    return Detection(
        run_id=run_id,
        service="payments-api",
        kind="burn",
        group_key=group_key,
        subject=None,
        snapshot={"sli": 0.86},
        severity_hint="SEV-2",
        summary="error budget burning fast",
        related_alerts=[],
    )


def attribution(aid: str = "ATT-0001", value: str = "20") -> Attribution:
    return Attribution(
        id=aid, object_name="ledger-pool", changes=[Change("maxPendingRequests", "1024", value)]
    )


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
def clock() -> ScenarioClock:
    return ScenarioClock()


@pytest.fixture
def svc(uow_factory: Callable[[], UnitOfWork], clock: ScenarioClock) -> IncidentService:
    return IncidentService(uow_factory, clock)


def history(svc: IncidentService, incident_id: str) -> list[EventType]:
    return [e.event_type for e in svc.history(incident_id)]


def drive(svc: IncidentService, incident_id: str, steps: Callable[[Incident, Stamp], object]) -> None:
    """Run aggregate commands the service does not offer yet (plans: R3, executions: R4) and save them."""
    with svc.uow_factory() as uow:
        incident = Incident.from_history(uow.events.load(incident_id))
        saved = incident.version
        steps(incident, Stamp(actor="test", role="system", at=T0 + timedelta(minutes=1)))
        uow.events.append(incident_id, list(incident.pending_events), expected_version=saved)
        uow.projection.update(incident)


def to_verifying(svc: IncidentService) -> str:
    incident_id = svc.report_detection(detection())
    svc.propose_attribution(incident_id, attribution(), actor="analysis")
    drive(
        svc,
        incident_id,
        lambda inc, by: (
            inc.propose_plan(plan_id="PLAN-0001", by=by),
            inc.request_approval(action_id="ACT-0001", by=by),
            inc.approve(action_id="ACT-0001", by=by),
            inc.mark_executed(action_id="ACT-0001", by=by),
        ),
    )
    return incident_id


def test_service_satisfies_the_port(svc: IncidentService) -> None:
    port: IncidentCommand = svc
    assert port.report_detection(detection()) == "INC-0001"


def test_detection_opens_incident_projection_and_history(svc: IncidentService, clock: ScenarioClock) -> None:
    incident_id = svc.report_detection(detection())
    row = svc.get(incident_id)
    assert (row["status"], row["severity"], row["run_id"], row["version"]) == (
        "DETECTED",
        "SEV-2",
        "RUN-0001",
        1,
    )
    assert history(svc, incident_id) == [E.INCIDENT_DETECTED]
    assert "RUN-0001" in clock.asked_for  # scenario time of the incident's own run


def test_same_group_updates_open_incident_new_group_or_run_opens_new(svc: IncidentService) -> None:
    first = svc.report_detection(detection())
    assert svc.report_detection(detection()) == first
    assert svc.report_detection(detection(group_key="payments-api:canary")) == "INC-0002"
    assert svc.report_detection(detection(run_id="RUN-0002")) == "INC-0003"
    assert history(svc, first) == [E.INCIDENT_DETECTED, E.INDICATOR_COMPUTED]


def test_recurrence_after_resolution_opens_a_new_incident(svc: IncidentService) -> None:
    incident_id = to_verifying(svc)
    svc.record_verification(incident_id, {"result": "recovered"}, actor="verifier")
    svc.close(incident_id, actor="demo-sre", role="sre_oncall", note="recovered")
    assert svc.get(incident_id)["status"] == "RESOLVED"
    assert svc.report_detection(detection()) == "INC-0002"


def test_attribution_confirm_and_correct(svc: IncidentService) -> None:
    incident_id = svc.report_detection(detection())
    assert svc.propose_attribution(incident_id, attribution(), actor="analysis") == "ATT-0001"
    svc.confirm_attribution(
        incident_id, actor="demo-sre", role="sre_oncall", note="matches the overflow logs"
    )
    assert (
        svc.correct_attribution(
            incident_id,
            attribution("ATT-0002", "10"),
            actor="demo-owner",
            role="service_owner",
            rationale="second field",
        )
        == "ATT-0002"
    )
    row = svc.get(incident_id)
    assert (row["status"], row["attribution_id"]) == ("ATTRIBUTED", "ATT-0002")
    assert history(svc, incident_id)[-3:] == [
        E.CAUSE_ATTRIBUTED,
        E.ATTRIBUTION_CONFIRMED,
        E.ATTRIBUTION_CORRECTED,
    ]


def test_correction_needs_a_rationale(svc: IncidentService) -> None:
    incident_id = svc.report_detection(detection())
    svc.propose_attribution(incident_id, attribution(), actor="analysis")
    with pytest.raises(ValidationFailed):
        svc.correct_attribution(
            incident_id, attribution("ATT-0002"), actor="a", role="sre_oncall", rationale=" "
        )


def test_decline_from_detected_goes_to_needs_review(svc: IncidentService) -> None:
    incident_id = svc.report_detection(detection())
    svc.decline_attribution(incident_id, "insufficient evidence", ["spans"], actor="analysis")
    assert svc.get(incident_id)["status"] == "NEEDS_REVIEW"
    assert history(svc, incident_id)[-2:] == [E.ATTRIBUTION_STARTED, E.CAUSE_DECLINED]


def test_impact_and_severity_change(svc: IncidentService) -> None:
    incident_id = svc.report_detection(detection())
    svc.record_impact(
        incident_id, {"user_visible_rate": 0.142}, Severity("SEV-1", "checkout failing"), actor="analysis"
    )
    svc.change_severity(
        incident_id, "SEV-2", "only one merchant affected", actor="demo-manager", role="eng_manager"
    )
    row = svc.get(incident_id)
    assert (row["severity"], row["severity_reason"]) == ("SEV-2", "only one merchant affected")
    with pytest.raises(ValidationFailed):
        svc.change_severity(incident_id, "SEV-3", "", actor="demo-manager", role="eng_manager")


def test_refused_close_is_saved_and_row_is_unchanged(svc: IncidentService) -> None:
    incident_id = to_verifying(svc)
    version = svc.get(incident_id)["version"]
    with pytest.raises(VerificationMissing):
        svc.close(incident_id, actor="demo-sre", role="sre_oncall", note="looks fine")
    assert history(svc, incident_id)[-1] is E.CLOSURE_REFUSED
    row = svc.get(incident_id)
    assert (row["status"], row["version"]) == ("VERIFYING", version + 1)


def test_not_recovered_goes_back_to_planning_with_reason(svc: IncidentService) -> None:
    incident_id = to_verifying(svc)
    svc.record_verification(
        incident_id, {"result": "not_recovered", "note": "error rate still high"}, actor="verifier"
    )
    assert svc.get(incident_id)["status"] == "PLANNING"
    assert svc.history(incident_id)[-1].note == "error rate still high"


def test_escalate_resume_reopen(svc: IncidentService) -> None:
    incident_id = to_verifying(svc)
    svc.escalate(incident_id, "recovery failed twice", actor="verifier")
    svc.resume(incident_id, actor="demo-sre", role="sre_oncall", reason="human handles the controller")
    row = svc.get(incident_id)
    assert row["status"] == "PLANNING"
    assert row["escalation_reasons"] == ["recovery failed twice"]


def test_back_to_review_asks_the_operator(svc: IncidentService) -> None:
    incident_id = svc.report_detection(detection())
    drive(svc, incident_id, lambda inc, by: inc.start_attribution(by))
    svc.back_to_review(incident_id, "Was CFG-014 deliberate?", actor="agent")
    assert svc.get(incident_id)["status"] == "NEEDS_REVIEW"


def test_invalid_move_changes_nothing(svc: IncidentService) -> None:
    incident_id = svc.report_detection(detection())
    with pytest.raises(InvalidTransition):
        svc.reopen(incident_id, actor="demo-sre", role="sre_oncall", reason="again")
    assert svc.get(incident_id)["version"] == 1
    assert history(svc, incident_id) == [E.INCIDENT_DETECTED]


def test_unknown_incident_is_not_found(svc: IncidentService) -> None:
    with pytest.raises(NotFound):
        svc.escalate("INC-9999", "x", actor="verifier")
    assert svc.get("INC-9999") is None


def test_not_yet_built_commands_name_their_task(svc: IncidentService) -> None:
    with pytest.raises(NotImplementedError, match="R3"):
        svc.propose_plan("INC-0001", plan=None, actor="planner")
    with pytest.raises(NotImplementedError, match="R4"):
        svc.execute_action("INC-0001", "ACT-0001", "k", actor="a", role="r")
