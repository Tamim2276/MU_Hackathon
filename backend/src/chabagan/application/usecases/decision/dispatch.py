"""Dispatcher (R4 S2): applies queued executions from the outbox, crash-safe (ET-56, 14A-3).

For each `execute` message: an execution that is no longer `queued` is only marked done
(it was applied before a crash). Otherwise each field change is applied through the
Remediation adapter with its own idempotency key, so a re-dispatch never makes a second
effect. Success: execution applied, incident EXECUTING -> VERIFYING (`action_executed`),
the stored idempotent response updated with the outcome. Failure: changes already made
are compensated (`action_compensated`), `action_failed` recorded, incident ESCALATED.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Any, Protocol

from chabagan.application.ports.idempotency import StoredResponse
from chabagan.application.ports.remediation import Remediation, RemediationCommand
from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.actions import EXECUTE_TOPIC
from chabagan.domain.lifecycle import Incident, IncidentStatus, Stamp
from chabagan.domain.safety import PlannedAction
from chabagan.domain.shared.events import EventType


class Clock(Protocol):
    def now(self, run_id: str | None = None) -> datetime: ...


def field_changes(action: PlannedAction) -> list[tuple[str, str]]:
    """(field, new value) pairs an action sets in the simulated world."""
    fields = action.params.get("fields")
    if isinstance(fields, dict):
        return [(str(f), str(v)) for f, v in fields.items()]
    return [
        (f"{action.type}.{k}", str(v)) for k, v in sorted(action.params.items()) if k not in ("to", "missing")
    ]


class Dispatcher:
    def __init__(self, uow_factory: Callable[[], UnitOfWork], remediation: Remediation, clock: Clock) -> None:
        self.uow_factory = uow_factory
        self._remediation = remediation
        self._clock = clock

    def run_once(
        self, worker_id: str = "worker", limit: int = 10, topics: frozenset[str] | None = None
    ) -> int:
        """Handle up to `limit` messages; returns how many were handled."""
        wanted = topics if topics is not None else frozenset({EXECUTE_TOPIC})
        if EXECUTE_TOPIC not in wanted:
            return 0
        with self.uow_factory() as uow:
            messages = uow.outbox.claim(worker_id, limit, frozenset({EXECUTE_TOPIC}))
        for message in messages:
            self._handle(message.id, dict(message.payload))
        return len(messages)

    def _handle(self, message_id: int, payload: dict[str, Any]) -> None:
        with self.uow_factory() as uow:
            execution = uow.executions.get(payload["execution_id"])
            if execution is None or execution.status != "queued":
                uow.outbox.done(message_id)
                return
            incident = Incident.from_history(uow.events.load(execution.context_id))
            saved = incident.version
            plan = uow.plans.get(payload["plan_id"])
            action = plan.action(execution.action_id) if plan else None
            by = Stamp(actor="dispatcher", role="system", at=self._clock.now(incident.run_id))
            if action is None:
                uow.executions.save(replace(execution, status="failed", error="action not found"))
                uow.outbox.done(message_id)
                return
            if action.type == "escalate":
                incident.escalate(reason=f"plan step: escalate to {action.params.get('to', 'owner')}", by=by)
                uow.executions.save(replace(execution, status="applied", applied_at=by.at))
            else:
                execution = self._apply(uow, incident, execution, action, by)
            if incident.pending_events:
                uow.events.append(incident.id, list(incident.pending_events), expected_version=saved)
                uow.projection.update(incident)
            stored = uow.idempotency.get(execution.idempotency_key)
            if stored is not None:
                body = {
                    **dict(stored.body),
                    "status": execution.status,
                    "before": execution.before_value,
                    "after": execution.after_value,
                    "error": execution.error,
                }
                uow.idempotency.update(
                    execution.idempotency_key, StoredResponse(200, body, stored.request_hash)
                )
            uow.outbox.done(message_id)

    def _apply(
        self, uow: UnitOfWork, incident: Incident, execution: Any, action: PlannedAction, by: Stamp
    ) -> Any:
        commands = [
            RemediationCommand(
                run_id=incident.run_id,
                action_id=action.id,
                idempotency_key=f"{execution.idempotency_key}:{f}",
                type=action.type,
                target=action.target,
                field=f,
                from_value=self._remediation.read_live(incident.run_id, action.target, f),
                to_value=value,
            )
            for f, value in field_changes(action)
        ]
        done: list[RemediationCommand] = []
        befores, afters = [], []
        pending: list[tuple[str, str | None]] = []  # Git PR path: (why, PR id) per merged, unsynced change
        for cmd in commands:
            try:
                result = self._remediation.apply(cmd)
            except Exception as err:  # adapter failure: undo what was done, then escalate
                result = None
                error = f"{type(err).__name__}: {err}"
            else:
                error = result.error if not result.ok else None
            if error is not None:
                for undo in reversed(done):
                    self._remediation.compensate(undo)
                if result is not None and result.handle and "CI rejected" in (result.error or ""):
                    incident.record_action_event(
                        event_type=EventType.PR_CI_FAILED,
                        action_id=action.id,
                        note=result.error or "",
                        by=by,
                        pr=result.handle,
                    )
                if done:
                    incident.record_action_event(
                        event_type=EventType.ACTION_COMPENSATED,
                        action_id=action.id,
                        note=f"undid {len(done)} change(s)",
                        by=by,
                    )
                incident.record_action_event(
                    event_type=EventType.ACTION_FAILED, action_id=action.id, note=error, by=by
                )
                if incident.status is IncidentStatus.EXECUTING:
                    incident.escalate(reason=f"{action.type} failed and was compensated: {error}", by=by)
                failed = replace(execution, status="compensated" if done else "failed", error=error)
                uow.executions.save(failed)
                return failed
            done.append(cmd)
            befores.append(f"{cmd.field.rsplit('.', 1)[-1]}={result.before}")
            afters.append(f"{cmd.field.rsplit('.', 1)[-1]}={result.after}")
            if result.pending:
                pending.append((result.pending, result.handle))
        if pending:  # merged in Git, not live yet: the incident stays EXECUTING until the sync is confirmed
            for why, handle in pending:
                incident.record_action_event(
                    event_type=EventType.PR_MERGED, action_id=action.id, note=why, by=by, pr=handle or ""
                )
            waiting = replace(
                execution,
                status="awaiting_sync",
                before_value=", ".join(befores),
                after_value=", ".join(afters),
                handle=", ".join(h for _, h in pending if h),
            )
            uow.executions.save(waiting)
            return waiting
        if incident.status is IncidentStatus.EXECUTING:
            incident.mark_executed(action_id=action.id, by=by)
        applied = replace(
            execution,
            status="applied",
            before_value=", ".join(befores),
            after_value=", ".join(afters),
            applied_at=by.at,
        )
        uow.executions.save(applied)
        return applied
