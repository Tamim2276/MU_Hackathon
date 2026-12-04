"""IncidentService: the real IncidentCommand (plan 4.6, R2 S3).

Every command is one unit of work: load the incident from its history, let the aggregate
decide, append the new events (optimistic concurrency) and update the projection, all
in one transaction. A refusal the aggregate records (closure_refused) is saved before
the error is raised again. Event times come from the clock of the incident's own run,
so a replayed scenario gets scenario time.

Types that do not exist yet (Yeaser's Attribution / Impact / SeverityDecision, R5's
Verification) are read by attribute name (plan 4.5) or as a mapping.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any, Protocol

from chabagan.application.ports.incidents import Detection
from chabagan.application.ports.uow import UnitOfWork
from chabagan.domain.lifecycle import Incident, Stamp
from chabagan.domain.shared.errors import DomainError, NotFound
from chabagan.domain.shared.events import RecordedEvent

SYSTEM = "system"


class Clock(Protocol):  # same shape as Yeaser's application/ports/clock.py
    def now(self, run_id: str | None = None) -> datetime: ...


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _as_dict(value: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    if isinstance(value, Mapping):
        return dict(value)
    return {"value": repr(value)}


def _attribution_args(a: Any) -> dict[str, Any]:
    change = _field(a, "changes")[0]
    return {
        "attribution_id": _field(a, "id"),
        "object_kind": _field(a, "object_kind"),
        "object_name": _field(a, "object_name"),
        "field": _field(change, "field"),
        "value": str(_field(change, "current")),
        "ruled_out": [_field(r, "candidate") for r in _field(a, "ruled_out", [])],
    }


class IncidentService:
    def __init__(self, uow_factory: Callable[[], UnitOfWork], clock: Clock) -> None:
        self.uow_factory = uow_factory
        self._clock = clock

    # ---------- reads ----------

    def get(self, incident_id: str) -> dict[str, Any] | None:
        with self.uow_factory() as uow:
            return uow.projection.get(incident_id)

    def list(self, **filters: str | None) -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            return uow.projection.list(**filters)

    def record_history(self, record_id: str) -> list[RecordedEvent]:
        """Every event that is about this record: an incident, plan, action, execution, attribution, ..."""
        with self.uow_factory() as uow:
            return uow.events.history(record_id)

    def history(self, incident_id: str) -> list[RecordedEvent]:
        with self.uow_factory() as uow:
            return uow.events.load(incident_id)

    # ---------- the one write path ----------

    def _run(
        self, incident_id: str, actor: str, role: str, command: Callable[[Incident, Stamp], object]
    ) -> None:
        refusal: DomainError | None = None
        with self.uow_factory() as uow:
            history = uow.events.load(incident_id)
            if not history:
                raise NotFound("incident", incident_id)
            incident = Incident.from_history(history)
            saved_version = incident.version
            by = Stamp(actor=actor, role=role, at=self._clock.now(incident.run_id))
            try:
                command(incident, by)
            except DomainError as err:
                refusal = err
            if incident.pending_events:
                uow.events.append(incident_id, list(incident.pending_events), expected_version=saved_version)
                uow.projection.update(incident)
        if refusal is not None:
            raise refusal

    # ---------- IncidentCommand ----------

    def report_detection(self, d: Detection) -> str:
        with self.uow_factory() as uow:
            open_id = uow.projection.find_open(d.run_id, d.group_key)
            if open_id is None:
                incident = Incident.detect(
                    incident_id=uow.ids.next("INC"),
                    run_id=d.run_id,
                    service=d.service,
                    group_key=d.group_key,
                    summary=d.summary,
                    severity=d.severity_hint,
                    by=Stamp(actor="detector", role=SYSTEM, at=self._clock.now(d.run_id)),
                )
                uow.events.append(incident.id, list(incident.pending_events), expected_version=0)
                uow.projection.update(incident)
                return incident.id
        self.record_indicator(open_id, d.snapshot)
        return open_id

    def record_indicator(self, incident_id: str, snapshot: Any) -> None:
        def command(inc: Incident, by: Stamp) -> None:
            ref = _field(snapshot, "id") or f"{incident_id}/indicator@{by.at.isoformat()}"
            inc.record_indicator(snapshot_ref=str(ref), by=by)

        self._run(incident_id, "detector", SYSTEM, command)

    def propose_attribution(self, incident_id: str, a: Any, actor: str) -> str:
        args = _attribution_args(a)

        def command(inc: Incident, by: Stamp) -> None:
            if inc.status.value == "DETECTED":
                inc.start_attribution(by)
            inc.attribute(**args, by=by)

        self._run(incident_id, actor, SYSTEM, command)
        return args["attribution_id"]

    def confirm_attribution(self, incident_id: str, actor: str, role: str, note: str) -> None:
        self._run(incident_id, actor, role, lambda inc, by: inc.confirm_attribution(note=note, by=by))

    def correct_attribution(
        self, incident_id: str, corrected: Any, actor: str, role: str, rationale: str
    ) -> str:
        args = _attribution_args(corrected)
        self._run(
            incident_id,
            actor,
            role,
            lambda inc, by: inc.correct_attribution(**args, rationale=rationale, by=by),
        )
        return args["attribution_id"]

    def decline_attribution(
        self, incident_id: str, reason: str, missing: list[str], actor: str, role: str = SYSTEM
    ) -> None:
        def command(inc: Incident, by: Stamp) -> None:
            if inc.status.value == "DETECTED":
                inc.start_attribution(by)
            inc.decline_attribution(reason=reason, missing=missing, by=by)

        self._run(incident_id, actor, role, command)

    def record_impact(self, incident_id: str, impact: Any, severity: Any, actor: str) -> None:
        self._run(
            incident_id,
            actor,
            SYSTEM,
            lambda inc, by: inc.assess_impact(
                level=_field(severity, "level"),
                reason=_field(severity, "reason"),
                impact=_as_dict(impact),
                impact_severity=_field(severity, "impact_severity"),
                by=by,
            ),
        )

    def change_severity(self, incident_id: str, level: str, reason: str, actor: str, role: str) -> None:
        self._run(
            incident_id, actor, role, lambda inc, by: inc.change_severity(level=level, reason=reason, by=by)
        )

    def record_verification(self, incident_id: str, v: Any, actor: str) -> None:
        recovered = _field(v, "result") == "recovered"
        reason = _field(v, "note") or str(_field(v, "result", ""))
        self._run(
            incident_id,
            actor,
            SYSTEM,
            lambda inc, by: inc.record_verification(recovered=recovered, reason=reason, by=by),
        )

    def close(
        self, incident_id: str, actor: str, role: str, note: str, budget: dict[str, Any] | None = None
    ) -> None:
        self._run(incident_id, actor, role, lambda inc, by: inc.close(note=note, by=by, budget=budget))

    def reopen(self, incident_id: str, actor: str, role: str, reason: str) -> None:
        self._run(incident_id, actor, role, lambda inc, by: inc.reopen(reason=reason, by=by))

    def escalate(self, incident_id: str, reason: str, actor: str) -> None:
        self._run(incident_id, actor, SYSTEM, lambda inc, by: inc.escalate(reason=reason, by=by))

    def resume(self, incident_id: str, actor: str, role: str, reason: str) -> None:
        self._run(incident_id, actor, role, lambda inc, by: inc.resume(reason=reason, by=by))

    def back_to_review(self, incident_id: str, question: str, actor: str) -> None:
        self._run(incident_id, actor, "agent", lambda inc, by: inc.ask_operator(question=question, by=by))

    def answer_review(self, incident_id: str, answer: str, actor: str, role: str) -> None:
        """The operator answers the agent's question: NEEDS_REVIEW -> ATTRIBUTING (R15)."""
        self._run(incident_id, actor, role, lambda inc, by: inc.answer_review(answer=answer, by=by))

    def record_guardrail(
        self,
        incident_id: str,
        event_type: Any,
        note: str,
        payload: Mapping[str, Any],
        actor: str = "guardrails",
    ) -> None:
        """injection_flagged / guardrail_rejected in the incident's history (R16)."""
        self._run(
            incident_id,
            actor,
            SYSTEM,
            lambda inc, by: inc.record_guardrail(event_type=event_type, note=note, by=by, payload=payload),
        )

    # ---------- built in later tasks ----------

    def propose_plan(self, incident_id: str, plan: Any, actor: str) -> str:
        raise NotImplementedError("propose_plan arrives with plans in R3")

    def edit_plan(self, plan_id: str, new_actions: list[Any], actor: str, role: str, rationale: str) -> str:
        raise NotImplementedError("edit_plan arrives with plans in R3")

    def decide_approval(
        self,
        plan_id: str,
        action_id: str | None,
        decision: str,
        args_hash: str,
        actor: str,
        role: str,
        rationale: str,
    ) -> None:
        raise NotImplementedError("decide_approval arrives with approvals in R3")

    def execute_action(
        self, incident_id: str, action_id: str, idempotency_key: str, actor: str, role: str
    ) -> Any:
        raise NotImplementedError("execute_action arrives with the ActionExecutor in R4")
