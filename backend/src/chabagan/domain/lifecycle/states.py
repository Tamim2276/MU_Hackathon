"""State pattern: each status class offers only the commands allowed from that status.

The base class refuses every command with INVALID_TRANSITION; a status class overrides
just the commands the 4.14 table allows. The incident aggregate delegates to its state.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from chabagan.domain.lifecycle.status import IncidentStatus
from chabagan.domain.shared.errors import ApprovalMissing, InvalidTransition, VerificationMissing
from chabagan.domain.shared.events import EventType

if TYPE_CHECKING:
    from chabagan.domain.lifecycle.incident import Incident, Stamp

S = IncidentStatus
E = EventType
AUTONOMY_FOR_UNAPPROVED_EXECUTION = "L3"


class IncidentState:
    status: ClassVar[IncidentStatus]

    def _refuse(self, attempted: IncidentStatus) -> None:
        raise InvalidTransition(current=self.status.value, attempted=attempted.value)

    def start_attribution(self, inc: Incident, by: Stamp) -> None:
        self._refuse(S.ATTRIBUTING)

    def attribute(self, inc: Incident, by: Stamp, payload: dict) -> None:
        self._refuse(S.ATTRIBUTED)

    def decline_attribution(self, inc: Incident, by: Stamp, reason: str, missing: list[str]) -> None:
        self._refuse(S.NEEDS_REVIEW)

    def confirm_attribution(self, inc: Incident, by: Stamp, note: str) -> None:
        self._refuse(S.ATTRIBUTED)

    def correct_attribution(self, inc: Incident, by: Stamp, payload: dict, rationale: str) -> None:
        self._refuse(S.ATTRIBUTED)

    def ask_operator(self, inc: Incident, by: Stamp, question: str) -> None:
        self._refuse(S.NEEDS_REVIEW)

    def answer_review(self, inc: Incident, by: Stamp, answer: str) -> None:
        self._refuse(S.ATTRIBUTING)

    def propose_plan(self, inc: Incident, by: Stamp, plan_id: str) -> None:
        self._refuse(S.PLANNING)

    def request_approval(self, inc: Incident, by: Stamp, action_id: str) -> None:
        self._refuse(S.AWAITING_APPROVAL)

    def edit_plan(self, inc: Incident, by: Stamp, new_plan_id: str, rationale: str) -> None:
        self._refuse(S.PLANNING)

    def approve(self, inc: Incident, by: Stamp, action_id: str, note: str) -> None:
        self._refuse(S.EXECUTING)

    def reject(self, inc: Incident, by: Stamp, action_id: str, rationale: str) -> None:
        self._refuse(S.NEEDS_REVIEW)

    def execute_without_approval(self, inc: Incident, by: Stamp, action_id: str, autonomy_level: str) -> None:
        self._refuse(S.EXECUTING)

    def time_out_approval(self, inc: Incident, by: Stamp, action_id: str) -> None:
        self._refuse(S.ESCALATED)

    def mark_executed(self, inc: Incident, by: Stamp, action_id: str) -> None:
        self._refuse(S.VERIFYING)

    def record_verification(self, inc: Incident, by: Stamp, recovered: bool, reason: str) -> None:
        self._refuse(S.VERIFYING)

    def escalate(self, inc: Incident, by: Stamp, reason: str) -> None:
        self._refuse(S.ESCALATED)

    def close(self, inc: Incident, by: Stamp, note: str, budget: dict | None = None) -> None:
        self._refuse(S.RESOLVED)

    def resume(self, inc: Incident, by: Stamp, reason: str) -> None:
        self._refuse(S.PLANNING)

    def reopen(self, inc: Incident, by: Stamp, reason: str) -> None:
        self._refuse(S.ATTRIBUTING)


class _CanEscalate(IncidentState):
    def escalate(self, inc: Incident, by: Stamp, reason: str) -> None:
        inc._move(S.ESCALATED, E.INCIDENT_ESCALATED, by, note=reason, payload={"reason": reason})


class Detected(IncidentState):
    status = S.DETECTED

    def start_attribution(self, inc: Incident, by: Stamp) -> None:
        inc._move(S.ATTRIBUTING, E.ATTRIBUTION_STARTED, by)


class Attributing(IncidentState):
    status = S.ATTRIBUTING

    def attribute(self, inc: Incident, by: Stamp, payload: dict) -> None:
        inc._move(S.ATTRIBUTED, E.CAUSE_ATTRIBUTED, by, payload=payload)

    def decline_attribution(self, inc: Incident, by: Stamp, reason: str, missing: list[str]) -> None:
        inc._move(
            S.NEEDS_REVIEW, E.CAUSE_DECLINED, by, note=reason, payload={"reason": reason, "missing": missing}
        )

    def ask_operator(self, inc: Incident, by: Stamp, question: str) -> None:
        inc._move(S.NEEDS_REVIEW, E.REVIEW_REQUESTED, by, note=question, payload={"question": question})


class NeedsReview(IncidentState):
    status = S.NEEDS_REVIEW

    def answer_review(self, inc: Incident, by: Stamp, answer: str) -> None:
        inc._move(S.ATTRIBUTING, E.OPERATOR_ANSWERED, by, note=answer, payload={"answer": answer})


class Attributed(IncidentState):
    status = S.ATTRIBUTED

    def confirm_attribution(self, inc: Incident, by: Stamp, note: str) -> None:
        inc._record(E.ATTRIBUTION_CONFIRMED, by, note=note, payload={"attribution_id": inc.attribution_id})

    def correct_attribution(self, inc: Incident, by: Stamp, payload: dict, rationale: str) -> None:
        inc._record(
            E.ATTRIBUTION_CORRECTED,
            by,
            note=rationale,
            before=inc.attribution_id,
            after=payload["attribution_id"],
            payload=payload,
        )

    def propose_plan(self, inc: Incident, by: Stamp, plan_id: str) -> None:
        inc._move(S.PLANNING, E.PLAN_PROPOSED, by, payload={"plan_id": plan_id})


class Planning(_CanEscalate):
    status = S.PLANNING

    def edit_plan(self, inc: Incident, by: Stamp, new_plan_id: str, rationale: str) -> None:
        inc._record(
            E.PLAN_EDITED,
            by,
            note=rationale,
            before=inc.plan_id,
            after=new_plan_id,
            payload={"plan_id": new_plan_id},
        )

    def request_approval(self, inc: Incident, by: Stamp, action_id: str) -> None:
        inc._move(S.AWAITING_APPROVAL, E.APPROVAL_REQUESTED, by, payload={"action_id": action_id})

    def execute_without_approval(self, inc: Incident, by: Stamp, action_id: str, autonomy_level: str) -> None:
        if autonomy_level != AUTONOMY_FOR_UNAPPROVED_EXECUTION:
            raise ApprovalMissing(
                action_id, approver_role="a role with approve_action", current_status=self.status.value
            )
        inc._move(
            S.EXECUTING,
            E.ACTION_DISPATCHED,
            by,
            payload={"action_id": action_id, "autonomy_level": autonomy_level},
        )


class AwaitingApproval(_CanEscalate):
    status = S.AWAITING_APPROVAL

    def edit_plan(self, inc: Incident, by: Stamp, new_plan_id: str, rationale: str) -> None:
        inc._record(
            E.PLAN_EDITED,
            by,
            note=rationale,
            before=inc.plan_id,
            after=new_plan_id,
            payload={"plan_id": new_plan_id},
        )

    def approve(self, inc: Incident, by: Stamp, action_id: str, note: str) -> None:
        inc._move(S.EXECUTING, E.APPROVAL_GRANTED, by, note=note, payload={"action_id": action_id})

    def reject(self, inc: Incident, by: Stamp, action_id: str, rationale: str) -> None:
        inc._move(S.NEEDS_REVIEW, E.APPROVAL_REJECTED, by, note=rationale, payload={"action_id": action_id})

    def time_out_approval(self, inc: Incident, by: Stamp, action_id: str) -> None:
        inc._record(E.APPROVAL_TIMED_OUT, by, payload={"action_id": action_id})
        reason = f"approval for {action_id} timed out"
        inc._move(S.ESCALATED, E.INCIDENT_ESCALATED, by, note=reason, payload={"reason": reason})


class Executing(_CanEscalate):
    status = S.EXECUTING

    def mark_executed(self, inc: Incident, by: Stamp, action_id: str) -> None:
        inc._move(S.VERIFYING, E.ACTION_EXECUTED, by, payload={"action_id": action_id})


class Verifying(_CanEscalate):
    status = S.VERIFYING

    def record_verification(self, inc: Incident, by: Stamp, recovered: bool, reason: str) -> None:
        if recovered:
            inc._record(E.RECOVERY_VERIFIED, by, payload={"recovered": True})
        else:
            inc._move(S.PLANNING, E.VERIFICATION_FAILED, by, note=reason, payload={"reason": reason})

    def close(self, inc: Incident, by: Stamp, note: str, budget: dict | None = None) -> None:
        if not inc.recovery_verified:
            inc._record(E.CLOSURE_REFUSED, by, note="no recorded recovery verification")
            raise VerificationMissing(inc.id)
        inc._move(S.RESOLVED, E.INCIDENT_RESOLVED, by, note=note, payload={"budget": budget or {}})


class Escalated(IncidentState):
    status = S.ESCALATED

    def resume(self, inc: Incident, by: Stamp, reason: str) -> None:
        inc._move(S.PLANNING, E.INCIDENT_RESUMED, by, note=reason, payload={"reason": reason})


class Resolved(IncidentState):
    status = S.RESOLVED

    def reopen(self, inc: Incident, by: Stamp, reason: str) -> None:
        inc._move(S.ATTRIBUTING, E.INCIDENT_REOPENED, by, note=reason, payload={"reason": reason})


STATE_FOR: dict[IncidentStatus, IncidentState] = {
    cls.status: cls()
    for cls in (
        Detected,
        Attributing,
        NeedsReview,
        Attributed,
        Planning,
        AwaitingApproval,
        Executing,
        Verifying,
        Escalated,
        Resolved,
    )
}
