"""Controller simulator (R4 S4): what Argo CD / Flux do to an out-of-band edit (plan 4.12, scenario G).

For each applied out-of-band execution whose target a GitOps controller owns:
- a deny sync window is open: the controller is held back; `sync_skipped` is recorded once;
- otherwise, once the controller's delay has passed on the scenario clock (Argo CD self-heal:
  `revert_within_seconds`, or the backoff list entry for the n-th revert; Flux: its interval),
  the Git value is written back, `self_heal_reverted` is recorded and the execution is `reverted`.
The Git value is the value before our edit, kept by the world per idempotency key.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Protocol

from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.actions import _find_action
from chabagan.application.usecases.decision.dispatch import field_changes
from chabagan.application.usecases.decision.plans import GuardFacts
from chabagan.domain.lifecycle import Incident, Stamp
from chabagan.domain.remediation.execution import Execution
from chabagan.domain.shared.events import EventType, RecordedEvent


class Clock(Protocol):
    def now(self, run_id: str | None = None) -> datetime: ...


class LiveWorld(Protocol):
    def write(self, run_id: str, target: str, field: str, value: str) -> None: ...
    def applied(self, key: str) -> tuple[str | None, str] | None: ...


class ControllerSimulator:
    def __init__(
        self, uow_factory: Callable[[], UnitOfWork], world: LiveWorld, facts: GuardFacts, clock: Clock
    ) -> None:
        self.uow_factory = uow_factory
        self._world = world
        self._facts = facts
        self._clock = clock

    def run_once(self) -> int:
        """One reconcile pass; returns how many out-of-band edits were reverted."""
        with self.uow_factory() as uow:
            applied = uow.executions.with_status("applied")
        return sum(self._reconcile(e.id) for e in applied if e.context_kind == "incident")

    def _reconcile(self, execution_id: str) -> bool:
        with self.uow_factory() as uow:
            execution = uow.executions.get(execution_id)
            if execution is None or execution.status != "applied" or execution.applied_at is None:
                return False
            found = _find_action(uow.plans.for_incident(execution.context_id), execution.action_id)
            if found is None or not found[1].out_of_band:
                return False
            action = found[1]
            history = uow.events.load(execution.context_id)
            incident = Incident.from_history(history)
            saved = incident.version
            now = self._clock.now(incident.run_id)
            owners = [c for c in self._facts.facts(incident.run_id, action).controllers if c.owns_target]
            by = Stamp(actor="controller_sim", role="system", at=now)
            reverted = False
            held = [c for c in owners if c.deny_window_active(now)]
            if held:
                if not _recorded(history, EventType.SYNC_SKIPPED, action.id):
                    c = held[0]
                    incident.record_action_event(
                        event_type=EventType.SYNC_SKIPPED,
                        action_id=action.id,
                        note=f"{c.name} deny sync window until {c.deny_window_ends}; edit not reverted yet",
                        by=by,
                        controller=c.name,
                        target=action.target,
                    )
            else:
                flaps = _reverts_of(history, action.target)
                timed = [(d, c) for c in owners if (d := c.revert_after(flaps)) is not None]
                if timed:
                    delay, c = min(timed, key=lambda t: t[0])
                    if now >= execution.applied_at + timedelta(seconds=delay):
                        self._revert(uow, incident, execution, action.target, field_changes(action))
                        incident.record_action_event(
                            event_type=EventType.SELF_HEAL_REVERTED,
                            action_id=action.id,
                            note=f"{c.name} reverted the out-of-band edit to {action.target} after {delay} s",
                            by=by,
                            controller=c.name,
                            target=action.target,
                            execution_id=execution.id,
                        )
                        reverted = True
            if incident.pending_events:
                uow.events.append(incident.id, list(incident.pending_events), expected_version=saved)
                uow.projection.update(incident)
            return reverted

    def _revert(
        self,
        uow: UnitOfWork,
        incident: Incident,
        execution: Execution,
        target: str,
        changes: list[tuple[str, str]],
    ) -> None:
        for field, _ in changes:
            done = self._world.applied(f"{execution.idempotency_key}:{field}")
            if done is not None and done[0] is not None:
                self._world.write(incident.run_id, target, field, done[0])  # back to what Git says
        uow.executions.save(replace(execution, status="reverted", error="reverted by the GitOps controller"))


def _recorded(history: list[RecordedEvent], event_type: EventType, action_id: str) -> bool:
    return any(e.event_type is event_type and e.payload.get("action_id") == action_id for e in history)


def _reverts_of(history: list[RecordedEvent], target: str) -> int:
    return sum(
        1
        for e in history
        if e.event_type is EventType.SELF_HEAL_REVERTED and e.payload.get("target") == target
    )
