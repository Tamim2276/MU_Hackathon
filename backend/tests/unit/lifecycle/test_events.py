"""DomainEvent / RecordedEvent: the §9 event names and the fields every history entry carries."""

from dataclasses import FrozenInstanceError, fields
from datetime import UTC, datetime, timedelta, timezone

import pytest

from chabagan.domain.shared.events import (
    REQUIRED_EVENT_TYPES,
    DomainEvent,
    EventType,
    RecordedEvent,
)

AT = datetime(2026, 5, 2, 2, 5, tzinfo=UTC)

# Exact names required by statement §9.
SECTION_9 = {
    "incident_detected",
    "indicator_computed",
    "cause_attributed",
    "cause_declined",
    "severity_changed",
    "plan_proposed",
    "approval_requested",
    "action_executed",
    "action_replayed",
    "action_refused",
    "recovery_verified",
    "incident_resolved",
    "incident_escalated",
}


def make_event(**overrides: object) -> DomainEvent:
    values: dict = {
        "event_type": EventType.INCIDENT_DETECTED,
        "at": AT,
        "actor": "detector",
        "role": "system",
        "record_id": "INC-1",
    }
    values.update(overrides)
    return DomainEvent(**values)


def test_all_section_9_event_types_exist_with_exact_names() -> None:
    assert {e.value for e in REQUIRED_EVENT_TYPES} == SECTION_9
    assert {e.value for e in EventType} >= SECTION_9


def test_extra_event_types_from_section_4_14_exist() -> None:
    for name in (
        "closure_refused",
        "incident_reopened",
        "incident_resumed",
        "approval_timed_out",
        "verification_failed",
        "guardrail_rejected",
        "injection_flagged",
    ):
        assert EventType(name).value == name


def test_event_type_accepts_plain_string() -> None:
    assert make_event(event_type="plan_proposed").event_type is EventType.PLAN_PROPOSED


def test_unknown_event_type_is_rejected() -> None:
    with pytest.raises(ValueError):
        make_event(event_type="incident_teleported")


def test_naive_time_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone"):
        make_event(at=datetime(2026, 5, 2, 2, 5))


def test_time_is_stored_in_utc() -> None:
    bst = timezone(timedelta(hours=6))
    event = make_event(at=datetime(2026, 5, 2, 8, 5, tzinfo=bst))
    assert event.at == AT
    assert event.at.utcoffset() == timedelta(0)


def test_actor_and_record_id_are_required() -> None:
    with pytest.raises(ValueError, match="actor"):
        make_event(actor=" ")
    with pytest.raises(ValueError, match="record_id"):
        make_event(record_id="")


def test_events_are_immutable() -> None:
    event = make_event()
    with pytest.raises(FrozenInstanceError):
        event.actor = "someone else"  # type: ignore[misc]


def test_payload_is_copied_so_caller_cannot_change_history() -> None:
    payload = {"reason": "burn rate"}
    event = make_event(payload=payload)
    payload["reason"] = "changed"
    assert event.payload == {"reason": "burn rate"}
    with pytest.raises(TypeError):
        event.payload["reason"] = "changed"  # type: ignore[index]


def test_recorded_event_has_every_history_field() -> None:
    names = {f.name for f in fields(RecordedEvent)}
    assert names == {
        "id",
        "stream_id",
        "seq",
        "event_type",
        "at",
        "actor",
        "role",
        "record_id",
        "note",
        "before",
        "after",
        "payload",
    }


def test_recorded_event_from_domain_keeps_all_values() -> None:
    event = make_event(note="burn 14.4x", before="DETECTED", after="ATTRIBUTING", payload={"tier": 1})
    rec = RecordedEvent.from_domain(event, id="EV-1", stream_id="INC-1", seq=1)
    assert (rec.id, rec.stream_id, rec.seq) == ("EV-1", "INC-1", 1)
    assert rec.to_domain() == event


def test_recorded_event_seq_starts_at_one() -> None:
    with pytest.raises(ValueError, match="seq"):
        RecordedEvent.from_domain(make_event(), id="EV-0", stream_id="INC-1", seq=0)
