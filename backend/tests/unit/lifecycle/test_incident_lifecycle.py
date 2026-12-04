"""Incident lifecycle (plan 4.13-4.14): ET-40, ET-41, closure refusal, reopen, escalation reason."""

from __future__ import annotations

import itertools
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from chabagan.domain.lifecycle import (
    ALLOWED_TRANSITIONS,
    Incident,
    IncidentStatus,
    Stamp,
)
from chabagan.domain.shared.errors import (
    ApprovalMissing,
    DomainError,
    InvalidTransition,
    ValidationFailed,
    VerificationMissing,
)
from chabagan.domain.shared.events import EventType, RecordedEvent

S = IncidentStatus
START = datetime(2026, 5, 2, 2, 5, tzinfo=UTC)
_tick = itertools.count()


def stamp(actor: str = "sre-person", role: str = "sre_oncall") -> Stamp:
    return Stamp(actor=actor, role=role, at=START + timedelta(seconds=next(_tick)))


# The 4.14 table, written out independently of the code.
TABLE_4_14 = {
    S.DETECTED: {S.ATTRIBUTING},
    S.ATTRIBUTING: {S.ATTRIBUTED, S.NEEDS_REVIEW},
    S.NEEDS_REVIEW: {S.ATTRIBUTING},
    S.ATTRIBUTED: {S.PLANNING},
    S.PLANNING: {S.AWAITING_APPROVAL, S.EXECUTING, S.ESCALATED},
    S.AWAITING_APPROVAL: {S.EXECUTING, S.NEEDS_REVIEW, S.ESCALATED},
    S.EXECUTING: {S.VERIFYING, S.ESCALATED},
    S.VERIFYING: {S.RESOLVED, S.PLANNING, S.ESCALATED},
    S.ESCALATED: {S.PLANNING},
    S.RESOLVED: {S.ATTRIBUTING},
}

Command = Callable[[Incident], None]

# Every command the aggregate offers, with valid arguments.
COMMANDS: dict[str, Command] = {
    "start_attribution": lambda i: i.start_attribution(stamp("detector", "system")),
    "attribute": lambda i: i.attribute(
        attribution_id="ATT-0001",
        object_name="payments-ledger-pool",
        field="maxPendingRequests",
        value="20",
        ruled_out=["notification-config: no overflow on that path"],
        by=stamp("analysis", "system"),
    ),
    "confirm_attribution": lambda i: i.confirm_attribution(note="matches the logs", by=stamp()),
    "correct_attribution": lambda i: i.correct_attribution(
        attribution_id="ATT-0002",
        object_name="payments-ledger-pool",
        field="http1MaxPendingRequests",
        value="10",
        ruled_out=["notification-config: no overflow on that path"],
        rationale="second field also changed",
        by=stamp(),
    ),
    "decline_attribution": lambda i: i.decline_attribution(
        reason="insufficient evidence", missing=["spans"], by=stamp("analysis", "system")
    ),
    "ask_operator": lambda i: i.ask_operator(
        question="Was this change deliberate?", by=stamp("agent", "agent")
    ),
    "answer_review": lambda i: i.answer_review(answer="not deliberate", by=stamp()),
    "propose_plan": lambda i: i.propose_plan(plan_id="PLN-1", by=stamp("planner", "system")),
    "request_approval": lambda i: i.request_approval(action_id="ACT-1", by=stamp("planner", "system")),
    "approve": lambda i: i.approve(action_id="ACT-1", note="ok", by=stamp()),
    "reject": lambda i: i.reject(action_id="ACT-1", rationale="wrong target", by=stamp()),
    "execute_without_approval": lambda i: i.execute_without_approval(
        action_id="ACT-1", autonomy_level="L3", by=stamp("agent", "agent")
    ),
    "time_out_approval": lambda i: i.time_out_approval(action_id="ACT-1", by=stamp("timer", "system")),
    "mark_executed": lambda i: i.mark_executed(action_id="ACT-1", by=stamp("worker", "system")),
    "verify_recovered": lambda i: i.record_verification(
        recovered=True, reason="", by=stamp("verifier", "system")
    ),
    "verify_not_recovered": lambda i: i.record_verification(
        recovered=False, reason="error rate still above objective", by=stamp("verifier", "system")
    ),
    "escalate": lambda i: i.escalate(reason="recovery failed", by=stamp("verifier", "system")),
    "close": lambda i: i.close(note="recovered", by=stamp()),
    "resume": lambda i: i.resume(reason="human takes over", by=stamp()),
    "reopen": lambda i: i.reopen(reason="symptom returned", by=stamp()),
}

# One command per allowed (from, to) pair and the history event it must append.
TRANSITION_COMMANDS: dict[tuple[IncidentStatus, IncidentStatus], tuple[str, EventType]] = {
    (S.DETECTED, S.ATTRIBUTING): ("start_attribution", EventType.ATTRIBUTION_STARTED),
    (S.ATTRIBUTING, S.ATTRIBUTED): ("attribute", EventType.CAUSE_ATTRIBUTED),
    (S.ATTRIBUTING, S.NEEDS_REVIEW): ("decline_attribution", EventType.CAUSE_DECLINED),
    (S.NEEDS_REVIEW, S.ATTRIBUTING): ("answer_review", EventType.OPERATOR_ANSWERED),
    (S.ATTRIBUTED, S.PLANNING): ("propose_plan", EventType.PLAN_PROPOSED),
    (S.PLANNING, S.AWAITING_APPROVAL): ("request_approval", EventType.APPROVAL_REQUESTED),
    (S.PLANNING, S.EXECUTING): ("execute_without_approval", EventType.ACTION_DISPATCHED),
    (S.PLANNING, S.ESCALATED): ("escalate", EventType.INCIDENT_ESCALATED),
    (S.AWAITING_APPROVAL, S.EXECUTING): ("approve", EventType.APPROVAL_GRANTED),
    (S.AWAITING_APPROVAL, S.NEEDS_REVIEW): ("reject", EventType.APPROVAL_REJECTED),
    (S.AWAITING_APPROVAL, S.ESCALATED): ("time_out_approval", EventType.INCIDENT_ESCALATED),
    (S.EXECUTING, S.VERIFYING): ("mark_executed", EventType.ACTION_EXECUTED),
    (S.EXECUTING, S.ESCALATED): ("escalate", EventType.INCIDENT_ESCALATED),
    (S.VERIFYING, S.RESOLVED): ("close", EventType.INCIDENT_RESOLVED),
    (S.VERIFYING, S.PLANNING): ("verify_not_recovered", EventType.VERIFICATION_FAILED),
    (S.VERIFYING, S.ESCALATED): ("escalate", EventType.INCIDENT_ESCALATED),
    (S.ESCALATED, S.PLANNING): ("resume", EventType.INCIDENT_RESUMED),
    (S.RESOLVED, S.ATTRIBUTING): ("reopen", EventType.INCIDENT_REOPENED),
}

# Command sequences that bring a new incident to each status.
PATHS: dict[IncidentStatus, list[str]] = {
    S.DETECTED: [],
    S.ATTRIBUTING: ["start_attribution"],
    S.ATTRIBUTED: ["start_attribution", "attribute"],
    S.NEEDS_REVIEW: ["start_attribution", "decline_attribution"],
    S.PLANNING: ["start_attribution", "attribute", "propose_plan"],
    S.AWAITING_APPROVAL: ["start_attribution", "attribute", "propose_plan", "request_approval"],
    S.EXECUTING: ["start_attribution", "attribute", "propose_plan", "request_approval", "approve"],
    S.VERIFYING: [
        "start_attribution",
        "attribute",
        "propose_plan",
        "request_approval",
        "approve",
        "mark_executed",
        "verify_recovered",
    ],
    S.ESCALATED: ["start_attribution", "attribute", "propose_plan", "escalate"],
    S.RESOLVED: [
        "start_attribution",
        "attribute",
        "propose_plan",
        "request_approval",
        "approve",
        "mark_executed",
        "verify_recovered",
        "close",
    ],
}


def new_incident() -> Incident:
    return Incident.detect(
        incident_id="INC-T1",
        run_id="RUN-T1",
        service="payments-api",
        group_key="payments-api:burn",
        summary="error budget burning",
        severity="SEV-2",
        by=stamp("detector", "system"),
    )


def incident_in(status: IncidentStatus) -> Incident:
    incident = new_incident()
    for name in PATHS[status]:
        COMMANDS[name](incident)
    assert incident.status is status
    return incident


def test_code_table_equals_the_4_14_table() -> None:
    assert {k: set(v) for k, v in ALLOWED_TRANSITIONS.items()} == TABLE_4_14


def test_every_allowed_pair_has_a_command_in_this_test() -> None:
    allowed = {(a, b) for a, targets in TABLE_4_14.items() for b in targets}
    assert set(TRANSITION_COMMANDS) == allowed


def test_detect_opens_in_detected_with_incident_detected_event() -> None:
    incident = new_incident()
    assert incident.status is S.DETECTED
    [event] = incident.pending_events
    assert event.event_type is EventType.INCIDENT_DETECTED
    assert (event.before, event.after) == (None, "DETECTED")


@pytest.mark.parametrize(("pair", "spec"), TRANSITION_COMMANDS.items(), ids=lambda x: str(x))
def test_et40_allowed_transition_sets_status_and_appends_history(
    pair: tuple[IncidentStatus, IncidentStatus], spec: tuple[str, EventType]
) -> None:
    source, target = pair
    command, expected_event = spec
    incident = incident_in(source)
    before_count = len(incident.pending_events)

    COMMANDS[command](incident)

    assert incident.status is target
    new_events = incident.pending_events[before_count:]
    assert new_events, "a transition must append a history event"
    last = new_events[-1]
    assert last.event_type is expected_event
    assert (last.before, last.after) == (source.value, target.value)
    assert last.record_id == incident.id


@pytest.mark.parametrize("source", list(S), ids=lambda s: s.value)
def test_et40_no_command_makes_a_forbidden_move(source: IncidentStatus) -> None:
    for name, command in COMMANDS.items():
        incident = incident_in(source)
        events_before = incident.pending_events
        try:
            command(incident)
        except InvalidTransition as err:
            assert incident.status is source
            assert incident.pending_events == events_before, f"{name} refused but changed history"
            assert err.context["current"] == source.value
            continue
        except DomainError:
            assert incident.status is source
            continue
        moved_to = incident.status
        if moved_to is not source:
            assert moved_to in TABLE_4_14[source], f"{name}: {source} -> {moved_to} is forbidden"


def test_invalid_transition_names_the_current_status() -> None:
    incident = incident_in(S.DETECTED)
    with pytest.raises(InvalidTransition) as info:
        incident.close(note="done", by=stamp())
    assert "DETECTED" in info.value.message


def test_close_without_verification_is_refused_and_the_refusal_is_recorded() -> None:
    incident = new_incident()
    for name in [
        "start_attribution",
        "attribute",
        "propose_plan",
        "request_approval",
        "approve",
        "mark_executed",
    ]:
        COMMANDS[name](incident)
    assert incident.status is S.VERIFYING

    with pytest.raises(VerificationMissing):
        incident.close(note="looks fine", by=stamp())

    assert incident.status is S.VERIFYING
    assert incident.pending_events[-1].event_type is EventType.CLOSURE_REFUSED
    assert incident.closures == ()


def test_close_after_recovery_stores_the_closure() -> None:
    incident = incident_in(S.RESOLVED)
    [closure] = incident.closures
    assert closure.closed_by == "sre-person"
    assert incident.closed_at == closure.closed_at


def test_reopen_keeps_the_original_closure_and_needs_new_verification() -> None:
    incident = incident_in(S.RESOLVED)
    original = incident.closures

    incident.reopen(reason="symptom returned", by=stamp())

    assert incident.status is S.ATTRIBUTING
    assert incident.closures == original
    assert incident.reopen_count == 1
    assert incident.closed_at is None
    assert incident.recovery_verified is False


def test_escalation_reason_is_kept_after_resume() -> None:
    incident = incident_in(S.PLANNING)
    incident.escalate(reason="guard refused: self-heal owner", by=stamp("planner", "system"))
    incident.resume(reason="human will handle the controller", by=stamp())
    assert incident.status is S.PLANNING
    assert incident.escalation_reasons == ("guard refused: self-heal owner",)


def test_approval_timeout_records_timeout_then_escalation() -> None:
    incident = incident_in(S.AWAITING_APPROVAL)
    incident.time_out_approval(action_id="ACT-1", by=stamp("timer", "system"))
    types = [e.event_type for e in incident.pending_events[-2:]]
    assert types == [EventType.APPROVAL_TIMED_OUT, EventType.INCIDENT_ESCALATED]
    assert "approval" in incident.escalation_reasons[-1]


def test_attribution_needs_object_field_value_and_a_ruled_out_candidate() -> None:
    incident = incident_in(S.ATTRIBUTING)
    with pytest.raises(ValidationFailed) as info:
        incident.attribute(
            attribution_id="ATT-0001", object_name="x", field="f", value="1", ruled_out=[], by=stamp()
        )
    assert info.value.context["field"] == "ruled_out"
    assert incident.status is S.ATTRIBUTING


def test_execute_without_approval_needs_autonomy_l3() -> None:
    incident = incident_in(S.PLANNING)
    with pytest.raises(ApprovalMissing):
        incident.execute_without_approval(action_id="ACT-1", autonomy_level="L2", by=stamp("agent", "agent"))
    assert incident.status is S.PLANNING


def test_escalate_and_resume_need_a_reason() -> None:
    incident = incident_in(S.PLANNING)
    with pytest.raises(ValidationFailed):
        incident.escalate(reason=" ", by=stamp())
    incident.escalate(reason="refused", by=stamp())
    with pytest.raises(ValidationFailed):
        incident.resume(reason="", by=stamp())


def test_severity_change_needs_a_reason_and_is_recorded() -> None:
    incident = incident_in(S.ATTRIBUTED)
    with pytest.raises(ValidationFailed) as info:
        incident.change_severity(level="SEV-1", reason="", by=stamp())
    assert info.value.context["field"] == "reason"
    incident.change_severity(level="SEV-1", reason="checkout fully down", by=stamp())
    last = incident.pending_events[-1]
    assert last.event_type is EventType.SEVERITY_CHANGED
    assert (last.before, last.after) == ("SEV-2", "SEV-1")
    assert incident.severity == "SEV-1"
    assert incident.status is S.ATTRIBUTED


def test_et41_rebuilding_from_history_equals_the_live_incident() -> None:
    incident = new_incident()
    for name in [
        "start_attribution",
        "decline_attribution",
        "answer_review",
        "attribute",
        "propose_plan",
        "request_approval",
        "approve",
        "mark_executed",
        "verify_not_recovered",
        "escalate",
        "resume",
        "request_approval",
        "approve",
        "mark_executed",
        "verify_recovered",
        "close",
        "reopen",
    ]:
        COMMANDS[name](incident)
    incident.change_severity(level="SEV-1", reason="wider impact", by=stamp())

    recorded = [
        RecordedEvent.from_domain(e, id=f"EV-{n}", stream_id=incident.id, seq=n)
        for n, e in enumerate(incident.pending_events, start=1)
    ]
    rebuilt = Incident.from_history(recorded)

    assert rebuilt.snapshot() == incident.snapshot()
    assert rebuilt.version == len(recorded)
    assert rebuilt.pending_events == ()


def test_from_history_rejects_a_stream_that_does_not_start_with_detection() -> None:
    incident = incident_in(S.ATTRIBUTING)
    second = incident.pending_events[1]
    with pytest.raises(ValueError, match="incident_detected"):
        Incident.from_history([second])


def test_confirm_and_correct_keep_status_and_track_the_current_attribution() -> None:
    incident = incident_in(S.ATTRIBUTED)
    COMMANDS["confirm_attribution"](incident)
    COMMANDS["correct_attribution"](incident)
    assert incident.status is S.ATTRIBUTED
    assert incident.attribution_id == "ATT-0002"
    last = incident.pending_events[-1]
    assert (last.event_type, last.before, last.after) == (
        EventType.ATTRIBUTION_CORRECTED,
        "ATT-0001",
        "ATT-0002",
    )


def test_attribution_keeps_the_object_kind() -> None:
    incident = incident_in(S.ATTRIBUTING)
    incident.attribute(
        attribution_id="ATT-0001",
        object_kind="DestinationRule",
        object_name="ledger-service",
        field="trafficPolicy.connectionPool.tcp.maxConnections",
        value="20",
        ruled_out=["notification-config"],
        by=stamp("analysis", "system"),
    )
    assert incident.pending_events[-1].payload["object_kind"] == "DestinationRule"
    assert incident.attributed_object == "DestinationRule/ledger-service"
    rebuilt = Incident.from_history(incident.pending_events)
    assert rebuilt.attributed_object == "DestinationRule/ledger-service"


def test_attribution_without_a_kind_keeps_the_name_only() -> None:
    incident = incident_in(S.ATTRIBUTING)
    COMMANDS["attribute"](incident)
    assert incident.pending_events[-1].payload["object_kind"] is None
    assert incident.attributed_object == "payments-ledger-pool"


@pytest.mark.parametrize("level", ["SEV-1", "SEV-2", "SEV-3"])
def test_impact_with_a_measured_level(level: str) -> None:
    incident = incident_in(S.ATTRIBUTED)
    incident.assess_impact(level=level, reason="measured", impact={}, by=stamp("analysis", "system"))
    assert (incident.severity, incident.impact_severity) == (level, level)


def test_unattributed_keeps_the_measured_level_in_impact_severity() -> None:
    incident = incident_in(S.NEEDS_REVIEW)
    incident.assess_impact(
        level="UNATTRIBUTED",
        reason="evidence insufficient: no spans, no logs",
        impact={"users": 1200},
        impact_severity="SEV-1",
        by=stamp("analysis", "system"),
    )
    assert (incident.severity, incident.impact_severity) == ("UNATTRIBUTED", "SEV-1")
    snap = incident.snapshot()
    assert (snap["severity"], snap["impact_severity"]) == ("UNATTRIBUTED", "SEV-1")
    assert Incident.from_history(incident.pending_events).snapshot() == snap


@pytest.mark.parametrize(("level", "measured"), [("SEV-4", None), ("", None), ("UNATTRIBUTED", "SEV-9")])
def test_impact_level_outside_the_plan_is_rejected(level: str, measured: str | None) -> None:
    incident = incident_in(S.ATTRIBUTED)
    with pytest.raises(ValidationFailed):
        incident.assess_impact(
            level=level, reason="x", impact={}, impact_severity=measured, by=stamp("analysis", "system")
        )
