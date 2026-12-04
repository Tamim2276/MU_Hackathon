"""History events (plan section 4.14).

A DomainEvent is what a command produces; a RecordedEvent is the same event after the
event store gave it an id, a stream and a sequence number. Events are never changed.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any


class EventType(StrEnum):
    # Required by statement §9 (exact names).
    INCIDENT_DETECTED = "incident_detected"
    INDICATOR_COMPUTED = "indicator_computed"
    CAUSE_ATTRIBUTED = "cause_attributed"
    CAUSE_DECLINED = "cause_declined"
    SEVERITY_CHANGED = "severity_changed"
    PLAN_PROPOSED = "plan_proposed"
    APPROVAL_REQUESTED = "approval_requested"
    ACTION_EXECUTED = "action_executed"
    ACTION_REPLAYED = "action_replayed"
    ACTION_REFUSED = "action_refused"
    RECOVERY_VERIFIED = "recovery_verified"
    INCIDENT_RESOLVED = "incident_resolved"
    INCIDENT_ESCALATED = "incident_escalated"
    # Extra types (plan section 4.14).
    ATTRIBUTION_STARTED = "attribution_started"  # DETECTED -> ATTRIBUTING (the plan names no event for it)
    ATTRIBUTION_CONFIRMED = "attribution_confirmed"
    ATTRIBUTION_CORRECTED = "attribution_corrected"
    IMPACT_ASSESSED = "impact_assessed"
    PLAN_EDITED = "plan_edited"
    APPROVAL_GRANTED = "approval_granted"
    APPROVAL_REJECTED = "approval_rejected"
    APPROVAL_TIMED_OUT = "approval_timed_out"
    ACTION_DISPATCHED = "action_dispatched"
    ACTION_FAILED = "action_failed"
    ACTION_COMPENSATED = "action_compensated"
    VERIFICATION_FAILED = "verification_failed"
    CLOSURE_REFUSED = "closure_refused"
    INCIDENT_REOPENED = "incident_reopened"
    INCIDENT_RESUMED = "incident_resumed"
    REVIEW_REQUESTED = "review_requested"
    OPERATOR_ANSWERED = "operator_answered"
    AGENT_STEP = "agent_step"
    GUARDRAIL_REJECTED = "guardrail_rejected"
    INJECTION_FLAGGED = "injection_flagged"
    AUTONOMY_CHANGED = "autonomy_changed"
    KILL_SWITCH_TOGGLED = "kill_switch_toggled"
    CONFIG_CHANGED = "config_changed"
    TELEMETRY_FAILOVER = "telemetry_failover"
    AI_UNAVAILABLE = "ai_unavailable"
    SELF_HEAL_REVERTED = "self_heal_reverted"
    SYNC_SKIPPED = "sync_skipped"  # a deny sync window held a controller back (plan 4.12)
    PR_MERGED = "pr_merged"  # R11: revert PR passed CI and merged; waiting for the controller sync
    PR_CI_FAILED = "pr_ci_failed"  # R11: CI rejected the revert PR; the PR was closed
    SYNC_CONFIRMED = "sync_confirmed"  # R11: the merged revert reached the cluster
    EVIDENCE_GAP_REPORTED = "evidence_gap_reported"
    CORRECTION_RECORDED = "correction_recorded"
    REVIEW_GENERATED = "review_generated"


REQUIRED_EVENT_TYPES: frozenset[EventType] = frozenset(
    {
        EventType.INCIDENT_DETECTED,
        EventType.INDICATOR_COMPUTED,
        EventType.CAUSE_ATTRIBUTED,
        EventType.CAUSE_DECLINED,
        EventType.SEVERITY_CHANGED,
        EventType.PLAN_PROPOSED,
        EventType.APPROVAL_REQUESTED,
        EventType.ACTION_EXECUTED,
        EventType.ACTION_REPLAYED,
        EventType.ACTION_REFUSED,
        EventType.RECOVERY_VERIFIED,
        EventType.INCIDENT_RESOLVED,
        EventType.INCIDENT_ESCALATED,
    }
)


def _utc(at: datetime) -> datetime:
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("event time must carry a timezone")
    return at.astimezone(UTC)


def _frozen(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    return MappingProxyType(copy.deepcopy(dict(payload)))


@dataclass(frozen=True)
class DomainEvent:
    event_type: EventType
    at: datetime
    actor: str
    role: str
    record_id: str
    note: str = ""
    before: Any = None
    after: Any = None
    payload: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_type", EventType(self.event_type))
        object.__setattr__(self, "at", _utc(self.at))
        if not self.actor.strip():
            raise ValueError("actor is required")
        if not self.record_id.strip():
            raise ValueError("record_id is required")
        object.__setattr__(self, "payload", _frozen(self.payload))


@dataclass(frozen=True)
class RecordedEvent:
    id: str
    stream_id: str
    seq: int
    event_type: EventType
    at: datetime
    actor: str
    role: str
    record_id: str
    note: str
    before: Any
    after: Any
    payload: Mapping[str, Any]

    def __post_init__(self) -> None:
        if self.seq < 1:
            raise ValueError("seq starts at 1")
        object.__setattr__(self, "event_type", EventType(self.event_type))
        object.__setattr__(self, "at", _utc(self.at))
        object.__setattr__(self, "payload", _frozen(self.payload))

    @classmethod
    def from_domain(cls, event: DomainEvent, *, id: str, stream_id: str, seq: int) -> RecordedEvent:
        return cls(
            id=id,
            stream_id=stream_id,
            seq=seq,
            event_type=event.event_type,
            at=event.at,
            actor=event.actor,
            role=event.role,
            record_id=event.record_id,
            note=event.note,
            before=event.before,
            after=event.after,
            payload=event.payload,
        )

    def to_domain(self) -> DomainEvent:
        return DomainEvent(
            event_type=self.event_type,
            at=self.at,
            actor=self.actor,
            role=self.role,
            record_id=self.record_id,
            note=self.note,
            before=self.before,
            after=self.after,
            payload=self.payload,
        )
