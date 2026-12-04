"""In-memory IncidentCommand fake (R2 S1) for building against before the real one (R2 S3).

It is honestly event-sourced: every call loads the incident's history from an
InMemoryEventStore, runs the command on the Incident aggregate and appends the new
events. Commands that belong to later tasks raise NotImplementedError naming the task.

Usage (Yeaser's detector / attribution tests):
    cmd = FakeIncidentCommand(now=clock.now)
    incident_id = cmd.report_detection(detection)
    cmd.get(incident_id).status            # IncidentStatus
    cmd.events.load(incident_id)           # the history
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from chabagan.adapters.persistence.memory.events import InMemoryEventStore
from chabagan.application.ports.incidents import Detection
from chabagan.domain.lifecycle import Incident, IncidentStatus, Stamp
from chabagan.domain.shared.errors import DomainError, NotFound


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_dict(value: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    if isinstance(value, Mapping):
        return dict(value)
    return {"value": repr(value)}


class FakeIncidentCommand:
    def __init__(
        self, now: Callable[[], datetime] = _utc_now, events: InMemoryEventStore | None = None
    ) -> None:
        self.now = now
        self.events = events or InMemoryEventStore()
        self.attributions: dict[str, list[Any]] = {}
        self.indicators: dict[str, list[Any]] = {}
        self.impacts: dict[str, list[Any]] = {}
        self._open_by_group: dict[str, str] = {}
        self._counter = 0

    # ---------- helpers for tests ----------

    def stamp(self, actor: str, role: str) -> Stamp:
        return Stamp(actor=actor, role=role, at=self.now())

    def get(self, incident_id: str) -> Incident:
        history = self.events.load(incident_id)
        if not history:
            raise NotFound("incident", incident_id)
        return Incident.from_history(history)

    def save(self, incident: Incident) -> None:
        self.events.append(
            incident.id,
            list(incident.pending_events),
            expected_version=incident.version - len(incident.pending_events),
        )
        incident.mark_saved()

    def _run(self, incident_id: str, command: Callable[[Incident], None]) -> None:
        incident = self.get(incident_id)
        try:
            command(incident)
        except DomainError:
            self.save(incident)  # a refusal (e.g. closure_refused) is history too
            raise
        self.save(incident)

    # ---------- the port ----------

    def report_detection(self, d: Detection) -> str:
        key = f"{d.run_id}|{d.group_key}"
        open_id = self._open_by_group.get(key)
        if open_id is not None and self.get(open_id).status is not IncidentStatus.RESOLVED:
            self.record_indicator(open_id, d.snapshot)
            return open_id
        self._counter += 1
        incident = Incident.detect(
            incident_id=f"INC-{self._counter:04d}",
            run_id=d.run_id,
            service=d.service,
            group_key=d.group_key,
            summary=d.summary,
            severity=d.severity_hint,
            by=self.stamp("detector", "system"),
        )
        self.save(incident)
        self._open_by_group[key] = incident.id
        self.indicators.setdefault(incident.id, []).append(d.snapshot)
        return incident.id

    def record_indicator(self, incident_id: str, snapshot: Any) -> None:
        self.get(incident_id)  # NotFound first
        stored = self.indicators.setdefault(incident_id, [])
        stored.append(snapshot)
        ref = f"{incident_id}/snapshot/{len(stored)}"
        self._run(
            incident_id, lambda i: i.record_indicator(snapshot_ref=ref, by=self.stamp("detector", "system"))
        )

    def propose_attribution(self, incident_id: str, a: Any, actor: str) -> str:
        def command(incident: Incident) -> None:
            by = self.stamp(actor, "system")
            if incident.status is IncidentStatus.DETECTED:
                incident.start_attribution(by)
            change = a.changes[0]
            incident.attribute(
                attribution_id=a.id,
                object_kind=getattr(a, "object_kind", None),
                object_name=a.object_name,
                field=change.field,
                value=str(change.current),
                ruled_out=[r.candidate for r in a.ruled_out],
                by=by,
            )

        self._run(incident_id, command)
        self.attributions.setdefault(incident_id, []).append(a)
        return a.id

    def decline_attribution(self, incident_id: str, reason: str, missing: list[str], actor: str) -> None:
        def command(incident: Incident) -> None:
            by = self.stamp(actor, "system")
            if incident.status is IncidentStatus.DETECTED:
                incident.start_attribution(by)
            incident.decline_attribution(reason=reason, missing=missing, by=by)

        self._run(incident_id, command)

    def record_impact(self, incident_id: str, impact: Any, severity: Any, actor: str) -> None:
        self._run(
            incident_id,
            lambda i: i.assess_impact(
                level=severity.level,
                reason=severity.reason,
                impact=_as_dict(impact),
                impact_severity=getattr(severity, "impact_severity", None),
                by=self.stamp(actor, "system"),
            ),
        )
        self.impacts.setdefault(incident_id, []).append(impact)

    def change_severity(self, incident_id: str, level: str, reason: str, actor: str, role: str) -> None:
        self._run(
            incident_id, lambda i: i.change_severity(level=level, reason=reason, by=self.stamp(actor, role))
        )

    def close(self, incident_id: str, actor: str, role: str, note: str) -> None:
        self._run(incident_id, lambda i: i.close(note=note, by=self.stamp(actor, role)))

    def reopen(self, incident_id: str, actor: str, role: str, reason: str) -> None:
        self._run(incident_id, lambda i: i.reopen(reason=reason, by=self.stamp(actor, role)))

    def escalate(self, incident_id: str, reason: str, actor: str) -> None:
        self._run(incident_id, lambda i: i.escalate(reason=reason, by=self.stamp(actor, "system")))

    def resume(self, incident_id: str, actor: str, role: str, reason: str) -> None:
        self._run(incident_id, lambda i: i.resume(reason=reason, by=self.stamp(actor, role)))

    def back_to_review(self, incident_id: str, question: str, actor: str) -> None:
        self._run(incident_id, lambda i: i.ask_operator(question=question, by=self.stamp(actor, "agent")))

    # ---------- built in later tasks ----------

    def confirm_attribution(self, incident_id: str, actor: str, role: str, note: str) -> None:
        raise NotImplementedError("confirm_attribution arrives in R2 S3")

    def correct_attribution(
        self, incident_id: str, corrected: Any, actor: str, role: str, rationale: str
    ) -> str:
        raise NotImplementedError("correct_attribution arrives in R2 S3")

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

    def record_verification(self, incident_id: str, v: Any, actor: str) -> None:
        raise NotImplementedError("record_verification arrives with verification in R5")
