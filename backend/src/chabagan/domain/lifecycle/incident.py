"""The incident aggregate (plan 4.13-4.14), rebuilt from its own history events.

Commands check their inputs, then ask the current state whether the move is allowed.
Every change is an event: `_record` applies it and keeps it in `pending_events` until
the event store saves it. `apply` is the only place that changes fields, so replaying
the saved history (`from_history`) gives exactly the same incident.

A refused closure is recorded (`closure_refused`) before VERIFICATION_MISSING is raised,
so the caller must also save `pending_events` when that error is raised.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from chabagan.domain.lifecycle.states import STATE_FOR, IncidentState
from chabagan.domain.lifecycle.status import IncidentStatus, can_move
from chabagan.domain.shared.errors import InvalidTransition, ValidationFailed
from chabagan.domain.shared.events import DomainEvent, EventType, RecordedEvent

E = EventType

# Events whose `after` value is the incident's new status.
STATUS_EVENTS: frozenset[EventType] = frozenset(
    {
        E.INCIDENT_DETECTED,
        E.ATTRIBUTION_STARTED,
        E.CAUSE_ATTRIBUTED,
        E.CAUSE_DECLINED,
        E.REVIEW_REQUESTED,
        E.OPERATOR_ANSWERED,
        E.PLAN_PROPOSED,
        E.APPROVAL_REQUESTED,
        E.APPROVAL_GRANTED,
        E.APPROVAL_REJECTED,
        E.ACTION_DISPATCHED,
        E.ACTION_EXECUTED,
        E.VERIFICATION_FAILED,
        E.INCIDENT_RESOLVED,
        E.INCIDENT_ESCALATED,
        E.INCIDENT_RESUMED,
        E.INCIDENT_REOPENED,
    }
)

# A new remediation attempt starts: any earlier recovery verification no longer counts.
_NEW_ATTEMPT: frozenset[EventType] = frozenset(
    {E.APPROVAL_GRANTED, E.ACTION_DISPATCHED, E.VERIFICATION_FAILED, E.INCIDENT_REOPENED}
)


MEASURED_LEVELS = ("SEV-1", "SEV-2", "SEV-3")
SEVERITY_LEVELS = (*MEASURED_LEVELS, "UNATTRIBUTED")  # plan 4.5 SeverityDecision.level

# What happened to one action, recorded without a status change.
ACTION_OUTCOME_EVENTS: frozenset[EventType] = frozenset(
    {
        E.ACTION_FAILED,
        E.ACTION_COMPENSATED,
        E.SELF_HEAL_REVERTED,
        E.SYNC_SKIPPED,
        E.PR_MERGED,
        E.PR_CI_FAILED,
        E.SYNC_CONFIRMED,
    }
)


@dataclass(frozen=True)
class Stamp:
    """Who acts, in which role, and when (the domain has no clock of its own)."""

    actor: str
    role: str
    at: datetime


@dataclass(frozen=True)
class Closure:
    closed_by: str
    role: str
    closed_at: datetime
    note: str


def _required(field: str, value: str) -> str:
    if not value or not value.strip():
        raise ValidationFailed(field, "must not be empty")
    return value


def _attribution_payload(
    attribution_id: str,
    object_name: str,
    field: str,
    value: str,
    ruled_out: list[str],
    object_kind: str | None = None,
) -> dict[str, Any]:
    """ATTRIBUTED needs object + field + value + at least one ruled-out candidate (4.14)."""
    payload = {
        "attribution_id": _required("attribution_id", attribution_id),
        "object_kind": object_kind or None,  # e.g. DestinationRule; None when the source names no kind
        "object_name": _required("object_name", object_name),
        "field": _required("field", field),
        "value": _required("value", value),
        "ruled_out": list(ruled_out),
    }
    if not ruled_out:
        raise ValidationFailed("ruled_out", "an attribution needs at least one ruled-out candidate")
    return payload


class Incident:
    def __init__(self) -> None:
        self.id = ""
        self.run_id = ""
        self.service = ""
        self.group_key = ""
        self.summary = ""
        self.status = IncidentStatus.DETECTED
        self.severity = ""
        self.severity_reason = ""
        self.attribution_id: str | None = None
        self.attributed_object: str | None = None  # "Kind/name" (or "name") of the attributed change
        self.impact_severity: str | None = None  # measured level (kept when the label is UNATTRIBUTED)
        self.plan_id: str | None = None
        self.version = 0
        self.opened_at: datetime | None = None
        self.updated_at: datetime | None = None
        self.closed_at: datetime | None = None
        self.recovery_verified = False
        self.reopen_count = 0
        self.budget_consumed: float | None = None  # % of the window's budget, at closure
        self.budget_remaining: float | None = None
        self._closures: list[Closure] = []
        self._escalation_reasons: list[str] = []
        self._pending: list[DomainEvent] = []

    # ---------- creation and rebuild ----------

    @classmethod
    def detect(
        cls,
        *,
        incident_id: str,
        run_id: str,
        service: str,
        group_key: str,
        summary: str,
        severity: str,
        by: Stamp,
    ) -> Incident:
        incident = cls()
        incident._apply_and_keep(
            DomainEvent(
                event_type=E.INCIDENT_DETECTED,
                at=by.at,
                actor=by.actor,
                role=by.role,
                record_id=_required("incident_id", incident_id),
                note=summary,
                before=None,
                after=IncidentStatus.DETECTED.value,
                payload={
                    "run_id": _required("run_id", run_id),
                    "service": _required("service", service),
                    "group_key": _required("group_key", group_key),
                    "summary": summary,
                    "severity": severity,
                },
            )
        )
        return incident

    @classmethod
    def from_history(cls, events: Iterable[RecordedEvent | DomainEvent]) -> Incident:
        incident = cls()
        for n, event in enumerate(events):
            if n == 0 and event.event_type is not E.INCIDENT_DETECTED:
                raise ValueError("an incident history must start with incident_detected")
            incident.apply(event)
        if incident.version == 0:
            raise ValueError("an incident history must start with incident_detected")
        return incident

    # ---------- read side ----------

    @property
    def state(self) -> IncidentState:
        return STATE_FOR[self.status]

    @property
    def pending_events(self) -> tuple[DomainEvent, ...]:
        return tuple(self._pending)

    @property
    def closures(self) -> tuple[Closure, ...]:
        return tuple(self._closures)

    @property
    def escalation_reasons(self) -> tuple[str, ...]:
        return tuple(self._escalation_reasons)

    def mark_saved(self) -> None:
        """Called by the event store after the pending events were appended."""
        self._pending.clear()

    def snapshot(self) -> dict[str, Any]:
        """Plain values for the `incidents` projection row (and for ET-41)."""
        return {
            "id": self.id,
            "run_id": self.run_id,
            "service": self.service,
            "group_key": self.group_key,
            "summary": self.summary,
            "status": self.status.value,
            "severity": self.severity,
            "severity_reason": self.severity_reason,
            "impact_severity": self.impact_severity,
            "attribution_id": self.attribution_id,
            "plan_id": self.plan_id,
            "version": self.version,
            "opened_at": self.opened_at,
            "updated_at": self.updated_at,
            "closed_at": self.closed_at,
            "recovery_verified": self.recovery_verified,
            "reopen_count": self.reopen_count,
            "budget_consumed": self.budget_consumed,
            "budget_remaining": self.budget_remaining,
            "closures": self.closures,
            "escalation_reasons": self.escalation_reasons,
        }

    # ---------- commands (inputs first, then the state decides) ----------

    def start_attribution(self, by: Stamp) -> None:
        self.state.start_attribution(self, by)

    def attribute(
        self,
        *,
        attribution_id: str,
        object_name: str,
        field: str,
        value: str,
        ruled_out: list[str],
        by: Stamp,
        object_kind: str | None = None,
    ) -> None:
        self.state.attribute(
            self, by, _attribution_payload(attribution_id, object_name, field, value, ruled_out, object_kind)
        )

    def confirm_attribution(self, *, note: str = "", by: Stamp) -> None:
        self.state.confirm_attribution(self, by, note)

    def correct_attribution(
        self,
        *,
        attribution_id: str,
        object_name: str,
        field: str,
        value: str,
        ruled_out: list[str],
        rationale: str,
        by: Stamp,
        object_kind: str | None = None,
    ) -> None:
        payload = _attribution_payload(attribution_id, object_name, field, value, ruled_out, object_kind)
        self.state.correct_attribution(self, by, payload, _required("rationale", rationale))

    def decline_attribution(self, *, reason: str, missing: list[str], by: Stamp) -> None:
        self.state.decline_attribution(self, by, _required("reason", reason), list(missing))

    def ask_operator(self, *, question: str, by: Stamp) -> None:
        self.state.ask_operator(self, by, _required("question", question))

    def answer_review(self, *, answer: str, by: Stamp) -> None:
        self.state.answer_review(self, by, _required("answer", answer))

    def propose_plan(self, *, plan_id: str, by: Stamp) -> None:
        self.state.propose_plan(self, by, _required("plan_id", plan_id))

    def edit_plan(self, *, new_plan_id: str, rationale: str, by: Stamp) -> None:
        self.state.edit_plan(
            self, by, _required("new_plan_id", new_plan_id), _required("rationale", rationale)
        )

    def request_approval(self, *, action_id: str, by: Stamp) -> None:
        self.state.request_approval(self, by, _required("action_id", action_id))

    def approve(self, *, action_id: str, note: str = "", by: Stamp) -> None:
        self.state.approve(self, by, _required("action_id", action_id), note)

    def reject(self, *, action_id: str, rationale: str, by: Stamp) -> None:
        self.state.reject(self, by, _required("action_id", action_id), _required("rationale", rationale))

    def execute_without_approval(self, *, action_id: str, autonomy_level: str, by: Stamp) -> None:
        self.state.execute_without_approval(self, by, _required("action_id", action_id), autonomy_level)

    def time_out_approval(self, *, action_id: str, by: Stamp) -> None:
        self.state.time_out_approval(self, by, _required("action_id", action_id))

    def mark_executed(self, *, action_id: str, by: Stamp) -> None:
        self.state.mark_executed(self, by, _required("action_id", action_id))

    def record_verification(self, *, recovered: bool, reason: str = "", by: Stamp) -> None:
        if not recovered:
            _required("reason", reason)
        self.state.record_verification(self, by, recovered, reason)

    def escalate(self, *, reason: str, by: Stamp) -> None:
        self.state.escalate(self, by, _required("reason", reason))

    def close(self, *, note: str = "", by: Stamp, budget: dict | None = None) -> None:
        """Human closure; `budget` is the error budget this incident consumed, stored with the closure."""
        self.state.close(self, by, note, budget)

    def resume(self, *, reason: str, by: Stamp) -> None:
        self.state.resume(self, by, _required("reason", reason))

    def reopen(self, *, reason: str, by: Stamp) -> None:
        self.state.reopen(self, by, _required("reason", reason))

    def change_severity(self, *, level: str, reason: str, by: Stamp) -> None:
        _required("level", level)
        _required("reason", reason)
        self._record(
            E.SEVERITY_CHANGED, by, note=reason, before=self.severity, after=level, payload={"reason": reason}
        )

    def assess_impact(
        self,
        *,
        level: str,
        reason: str,
        impact: Mapping[str, Any],
        by: Stamp,
        impact_severity: str | None = None,
    ) -> None:
        """Impact assessed: sets the severity with its reason. UNATTRIBUTED (evidence insufficient)
        keeps the measured level in impact_severity (plan 4.5 step 5)."""
        if _required("level", level) not in SEVERITY_LEVELS:
            raise ValidationFailed("level", f"must be one of {', '.join(SEVERITY_LEVELS)}")
        _required("reason", reason)
        measured = impact_severity or (level if level != "UNATTRIBUTED" else None)
        if measured is not None and measured not in MEASURED_LEVELS:
            raise ValidationFailed("impact_severity", f"must be one of {', '.join(MEASURED_LEVELS)}")
        self._record(
            E.IMPACT_ASSESSED,
            by,
            note=reason,
            before=self.severity,
            after=level,
            payload={"reason": reason, "impact": dict(impact), "impact_severity": measured},
        )

    def record_action_event(
        self, *, event_type: EventType, action_id: str, note: str, by: Stamp, **facts: str
    ) -> None:
        """What happened to one action, without a status change: action_failed / action_compensated,
        or what a GitOps controller did to it (self_heal_reverted, sync_skipped)."""
        if event_type not in ACTION_OUTCOME_EVENTS:
            raise ValueError(f"{event_type} is not an action outcome event")
        self._record(event_type, by, note=note, payload={"action_id": action_id, **facts})

    def record_guardrail(
        self, *, event_type: EventType, note: str, by: Stamp, payload: Mapping[str, Any] | None = None
    ) -> None:
        """A guardrail outcome on this incident, without a status change (R16): injection_flagged or
        guardrail_rejected. The text that triggered it stays evidence; nothing it says is obeyed."""
        if event_type not in (E.INJECTION_FLAGGED, E.GUARDRAIL_REJECTED):
            raise ValueError(f"{event_type} is not a guardrail event")
        self._record(event_type, by, note=note, payload=dict(payload or {}))

    def record_replay(self, *, action_id: str, idempotency_key: str, by: Stamp) -> None:
        """A repeated request with the same key: no new effect, but the history shows it (ET-51)."""
        self._record(
            E.ACTION_REPLAYED, by, payload={"action_id": action_id, "idempotency_key": idempotency_key}
        )

    def record_indicator(self, *, snapshot_ref: str, by: Stamp) -> None:
        self._record(
            E.INDICATOR_COMPUTED, by, payload={"snapshot_ref": _required("snapshot_ref", snapshot_ref)}
        )

    # ---------- used by the state classes ----------

    def _move(
        self,
        target: IncidentStatus,
        event_type: EventType,
        by: Stamp,
        *,
        note: str = "",
        payload: Mapping[str, Any] | None = None,
    ) -> None:
        if not can_move(self.status, target):  # second check, independent of the state classes
            raise InvalidTransition(current=self.status.value, attempted=target.value)
        self._record(event_type, by, note=note, before=self.status.value, after=target.value, payload=payload)

    def _record(
        self,
        event_type: EventType,
        by: Stamp,
        *,
        note: str = "",
        before: Any = None,
        after: Any = None,
        payload: Mapping[str, Any] | None = None,
    ) -> None:
        self._apply_and_keep(
            DomainEvent(
                event_type=event_type,
                at=by.at,
                actor=by.actor,
                role=by.role,
                record_id=self.id,
                note=note,
                before=before,
                after=after,
                payload=payload or {},
            )
        )

    def _apply_and_keep(self, event: DomainEvent) -> None:
        self.apply(event)
        self._pending.append(event)

    # ---------- the only place that changes fields ----------

    def apply(self, event: RecordedEvent | DomainEvent) -> None:
        t = event.event_type
        p = event.payload
        if t is E.INCIDENT_DETECTED:
            self.id = event.record_id
            self.run_id = p["run_id"]
            self.service = p["service"]
            self.group_key = p["group_key"]
            self.summary = p["summary"]
            self.severity = p["severity"]
            self.opened_at = event.at
        if t in STATUS_EVENTS:
            self.status = IncidentStatus(event.after)
        if t in _NEW_ATTEMPT:
            self.recovery_verified = False
        if t is E.PLAN_PROPOSED:
            self.plan_id = p["plan_id"]
        elif t is E.PLAN_EDITED:
            self.plan_id = event.after
        if t is E.CAUSE_ATTRIBUTED:
            self.attribution_id = p["attribution_id"]
        elif t is E.ATTRIBUTION_CORRECTED:
            self.attribution_id = event.after
        if t in (E.CAUSE_ATTRIBUTED, E.ATTRIBUTION_CORRECTED) and p.get("object_name"):
            kind = p.get("object_kind")
            self.attributed_object = f"{kind}/{p['object_name']}" if kind else p["object_name"]
        if t is E.RECOVERY_VERIFIED:
            self.recovery_verified = True
        elif t in (E.SEVERITY_CHANGED, E.IMPACT_ASSESSED):
            self.severity = event.after
            self.severity_reason = p["reason"]
            if t is E.IMPACT_ASSESSED:
                self.impact_severity = p.get("impact_severity")
        elif t is E.INCIDENT_RESOLVED:
            self._closures.append(Closure(event.actor, event.role, event.at, event.note))
            self.closed_at = event.at
            budget = (p or {}).get("budget") or {}
            self.budget_consumed = budget.get("consumed_pct")
            self.budget_remaining = budget.get("remaining_pct")
        elif t is E.INCIDENT_ESCALATED:
            self._escalation_reasons.append(p["reason"])
        elif t is E.INCIDENT_REOPENED:
            self.reopen_count += 1
            self.closed_at = None
        self.version += 1
        self.updated_at = event.at
