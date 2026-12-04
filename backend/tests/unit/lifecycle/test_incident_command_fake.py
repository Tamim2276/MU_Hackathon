"""The IncidentCommand fake that Yeaser's detector and attribution code use until R2 S3."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from chabagan.application.ports.incidents import Detection, IncidentCommand
from chabagan.domain.lifecycle import IncidentStatus
from chabagan.domain.shared.errors import NotFound, VerificationMissing
from chabagan.domain.shared.events import EventType
from tests.fakes.incident_command import FakeIncidentCommand

S = IncidentStatus


def detection(group_key: str = "payments-api:burn", run_id: str = "RUN-1") -> Detection:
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


# Stand-ins with the attribute names of Yeaser's domain types (plan 4.5).
@dataclass
class Change:
    field: str
    previous: str
    current: str


@dataclass
class RuledOut:
    candidate: str
    reason: str
    evidence_refs: list[str] = field(default_factory=list)


@dataclass
class Attribution:
    id: str
    object_name: str
    changes: list[Change]
    ruled_out: list[RuledOut]
    support: str = "supported"


@dataclass
class Severity:
    level: str
    reason: str


def attribution() -> Attribution:
    return Attribution(
        id="ATT-0001",
        object_name="ledger-pool",
        changes=[Change("maxPendingRequests", "1024", "20")],
        ruled_out=[RuledOut("notification-config", "no overflow on that path")],
    )


@pytest.fixture
def cmd() -> FakeIncidentCommand:
    return FakeIncidentCommand(now=lambda: datetime(2026, 5, 2, 2, 5, tzinfo=UTC))


def test_fake_satisfies_the_port(cmd: FakeIncidentCommand) -> None:
    port: IncidentCommand = cmd
    assert port.report_detection(detection()).startswith("INC-")


def test_detection_opens_an_incident_with_history(cmd: FakeIncidentCommand) -> None:
    incident_id = cmd.report_detection(detection())
    assert cmd.get(incident_id).status is S.DETECTED
    assert [e.event_type for e in cmd.events.load(incident_id)] == [EventType.INCIDENT_DETECTED]


def test_same_group_key_updates_the_open_incident(cmd: FakeIncidentCommand) -> None:
    first = cmd.report_detection(detection())
    again = cmd.report_detection(detection())
    other = cmd.report_detection(detection(group_key="payments-api:canary"))
    assert again == first
    assert other != first
    types = [e.event_type for e in cmd.events.load(first)]
    assert types == [EventType.INCIDENT_DETECTED, EventType.INDICATOR_COMPUTED]


def test_recurrence_after_resolution_opens_a_new_incident(cmd: FakeIncidentCommand) -> None:
    first = cmd.report_detection(detection())
    cmd.propose_attribution(first, attribution(), actor="analysis")
    inc = cmd.get(first)
    inc.propose_plan(plan_id="PLN-1", by=cmd.stamp("planner", "system"))
    inc.request_approval(action_id="ACT-1", by=cmd.stamp("planner", "system"))
    inc.approve(action_id="ACT-1", by=cmd.stamp("sre", "sre_oncall"))
    inc.mark_executed(action_id="ACT-1", by=cmd.stamp("worker", "system"))
    inc.record_verification(recovered=True, by=cmd.stamp("verifier", "system"))
    cmd.save(inc)
    cmd.close(first, actor="sre", role="sre_oncall", note="recovered")
    assert cmd.report_detection(detection()) != first


def test_propose_attribution_moves_to_attributed(cmd: FakeIncidentCommand) -> None:
    incident_id = cmd.report_detection(detection())
    assert cmd.propose_attribution(incident_id, attribution(), actor="analysis") == "ATT-0001"
    assert cmd.get(incident_id).status is S.ATTRIBUTED
    last = cmd.events.load(incident_id)[-1]
    assert last.event_type is EventType.CAUSE_ATTRIBUTED
    assert last.payload["field"] == "maxPendingRequests" and last.payload["value"] == "20"
    assert cmd.attributions[incident_id] == [attribution()]


def test_decline_attribution_moves_to_needs_review(cmd: FakeIncidentCommand) -> None:
    incident_id = cmd.report_detection(detection())
    cmd.decline_attribution(incident_id, "insufficient evidence", ["spans", "revisions"], actor="analysis")
    assert cmd.get(incident_id).status is S.NEEDS_REVIEW
    assert cmd.events.load(incident_id)[-1].payload["missing"] == ["spans", "revisions"]


def test_record_impact_sets_severity_with_reason(cmd: FakeIncidentCommand) -> None:
    incident_id = cmd.report_detection(detection())
    cmd.record_impact(
        incident_id, {"user_visible_rate": 0.14}, Severity("SEV-1", "checkout down"), actor="analysis"
    )
    inc = cmd.get(incident_id)
    assert (inc.severity, inc.severity_reason) == ("SEV-1", "checkout down")
    assert cmd.events.load(incident_id)[-1].event_type is EventType.IMPACT_ASSESSED


def test_refused_close_is_still_saved_in_history(cmd: FakeIncidentCommand) -> None:
    incident_id = cmd.report_detection(detection())
    cmd.propose_attribution(incident_id, attribution(), actor="analysis")
    inc = cmd.get(incident_id)
    inc.propose_plan(plan_id="PLN-1", by=cmd.stamp("planner", "system"))
    inc.request_approval(action_id="ACT-1", by=cmd.stamp("planner", "system"))
    inc.approve(action_id="ACT-1", by=cmd.stamp("sre", "sre_oncall"))
    inc.mark_executed(action_id="ACT-1", by=cmd.stamp("worker", "system"))
    cmd.save(inc)
    with pytest.raises(VerificationMissing):
        cmd.close(incident_id, actor="sre", role="sre_oncall", note="looks fine")
    assert cmd.events.load(incident_id)[-1].event_type is EventType.CLOSURE_REFUSED


def test_unknown_incident_is_not_found(cmd: FakeIncidentCommand) -> None:
    with pytest.raises(NotFound):
        cmd.record_indicator("INC-9999", {"sli": 1.0})


def test_not_yet_built_commands_say_which_task_builds_them(cmd: FakeIncidentCommand) -> None:
    with pytest.raises(NotImplementedError, match="R3"):
        cmd.propose_plan("INC-0001", plan=None, actor="planner")
