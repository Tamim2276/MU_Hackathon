"""Verifier (R5 S1): checks every VERIFYING incident on each tick (plan 4.13).

Readings come from Yeaser's IndicatorEvaluator on the tail telemetry (short-window burn of the
user-visible error rate) at the last `hold_ticks` tick times, so a restart loses nothing.
Outcomes (domain/remediation/verification.py):
- recovered        -> `recovery_verified`; the incident waits for a human to close it;
- symptom_persists -> `verification_failed` -> PLANNING; the planner proposes a held shed_load (M);
- not_recovered    -> `verification_failed` -> PLANNING; re-plan without the step already tried;
- worse/exhausted  -> our applied changes are compensated -> ESCALATED (H). Never a loop.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Protocol

from chabagan.application.ports.remediation import Remediation, RemediationCommand
from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.dispatch import field_changes
from chabagan.domain.lifecycle import Incident, IncidentStatus, Stamp
from chabagan.domain.remediation.execution import Execution
from chabagan.domain.remediation.verification import Outcome, Reading, VerificationConfig, judge
from chabagan.domain.safety import PlannedAction
from chabagan.domain.shared.errors import NotFound
from chabagan.domain.shared.events import EventType, RecordedEvent


class Clock(Protocol):
    def now(self, run_id: str | None = None) -> datetime: ...


class Evaluator(Protocol):
    def evaluate(self, run_id: str, service: str, at: datetime | None = None) -> Any: ...


class LiveWorld(Protocol):
    def read(self, run_id: str, target: str, field: str) -> str | None: ...


class Replanner(Protocol):
    def replan(self, incident_id: str, *, symptom_persists: bool, reason: str, actor: str = ...) -> Any: ...


def short_burn(snapshot: Any) -> float | None:
    """Burn of the shortest window (error rate / allowed error rate); None when there is no data."""
    if getattr(snapshot, "no_data", False):
        return None
    burn = (getattr(snapshot, "single_window_burn", None) or {}).get("burn")
    return float(burn) if burn is not None else None


class Verifier:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        evaluator: Evaluator,
        world: LiveWorld,
        remediation: Remediation,
        planner: Replanner,
        config: VerificationConfig,
        clock: Clock,
    ) -> None:
        self.uow_factory = uow_factory
        self._evaluator = evaluator
        self._world = world
        self._remediation = remediation
        self._planner = planner
        self._cfg = config
        self._clock = clock

    def run_once(self) -> dict[str, str]:
        """One pass; returns {incident id: outcome kind} for the incidents that were checked."""
        with self.uow_factory() as uow:
            ids = [row["id"] for row in uow.projection.list(status=IncidentStatus.VERIFYING.value)]
        done: dict[str, str] = {}
        for incident_id in ids:
            outcome = self.verify(incident_id)
            if outcome is not None:
                done[incident_id] = outcome.kind
        return done

    def verify(self, incident_id: str) -> Outcome | None:
        with self.uow_factory() as uow:
            history = uow.events.load(incident_id)
            if not history:
                return None
            incident = Incident.from_history(history)
            saved = incident.version
            if incident.status is not IncidentStatus.VERIFYING or incident.recovery_verified:
                return None  # already verified: waits for a human to close it
            steps = self._current_steps(uow, incident)
            if not steps:
                return None
            now = self._clock.now(incident.run_id)
            applied_at = max(e.applied_at for e, _ in steps if e.applied_at is not None)
            try:
                readings = self._readings(incident, applied_at, now)
                baseline = Reading(applied_at, short_burn(self._evaluate(incident, applied_at)))
            except (NotFound, KeyError):
                return None  # the run is not known here (yet): try again next tick
            outcome = judge(
                cause_removed=self._cause_removed(incident.run_id, steps),
                readings=readings,
                baseline=baseline,
                applied_at=applied_at,
                now=now,
                failed_attempts=_count(history, EventType.VERIFICATION_FAILED),
                cfg=self._cfg,
            )
            by = Stamp(actor="verifier", role="system", at=now)
            if outcome.kind == "wait":
                return outcome
            if outcome.kind == "recovered":
                incident.record_verification(recovered=True, reason=outcome.reason, by=by)
            elif outcome.kind in ("worse", "exhausted"):
                self._compensate(uow, incident, steps, by)
                incident.escalate(reason=f"recovery failed: {outcome.reason}", by=by)
            else:
                incident.record_verification(recovered=False, reason=outcome.reason, by=by)
            uow.events.append(incident.id, list(incident.pending_events), expected_version=saved)
            uow.projection.update(incident)
        if outcome.kind in ("symptom_persists", "not_recovered"):
            self._planner.replan(
                incident_id, symptom_persists=outcome.kind == "symptom_persists", reason=outcome.reason
            )
        return outcome

    # ---------- helpers ----------

    def _current_steps(self, uow: UnitOfWork, incident: Incident) -> list[tuple[Execution, PlannedAction]]:
        """Executions of the current plan that reached the world (applied, or reverted by a controller)."""
        plan = uow.plans.get(incident.plan_id) if incident.plan_id else None
        if plan is None:
            return []
        out = []
        for e in uow.executions.for_context(incident.id):
            action = plan.action(e.action_id)
            if action is not None and e.status in ("applied", "reverted") and e.applied_at is not None:
                out.append((e, action))
        return out

    def _evaluate(self, incident: Incident, at: datetime) -> Any:
        return self._evaluator.evaluate(incident.run_id, incident.service, at=at)

    def _readings(self, incident: Incident, applied_at: datetime, now: datetime) -> list[Reading]:
        tick = timedelta(seconds=self._cfg.tick_seconds)
        times = [now - tick * n for n in reversed(range(self._cfg.hold_ticks))]
        return [Reading(t, short_burn(self._evaluate(incident, t))) for t in times if t >= applied_at]

    def _cause_removed(self, run_id: str, steps: list[tuple[Execution, PlannedAction]]) -> bool:
        for execution, action in steps:
            if execution.status != "applied":
                return False  # a controller reverted it
            # out-of-band edits and synced Git reverts alike: the live value must be the one we set
            for target_field, value in field_changes(action) if action.params.get("fields") else []:
                if self._world.read(run_id, action.target, target_field) != value:
                    return False
        return True

    def _compensate(
        self, uow: UnitOfWork, incident: Incident, steps: list[tuple[Execution, PlannedAction]], by: Stamp
    ) -> None:
        for execution, action in steps:
            if execution.status != "applied" or not action.params.get("fields"):
                continue
            for target_field, value in field_changes(action):
                self._remediation.compensate(
                    RemediationCommand(
                        run_id=incident.run_id,
                        action_id=action.id,
                        idempotency_key=f"{execution.idempotency_key}:{target_field}",
                        type=action.type,
                        target=action.target,
                        field=target_field,
                        from_value=value,
                        to_value=value,
                    )
                )
            incident.record_action_event(
                event_type=EventType.ACTION_COMPENSATED,
                action_id=action.id,
                note="recovery failed; our change was undone",
                by=by,
            )
            uow.executions.save(
                replace(execution, status="compensated", error="compensated after verification")
            )


def _count(history: list[RecordedEvent], event_type: EventType) -> int:
    return sum(1 for e in history if e.event_type is event_type)
