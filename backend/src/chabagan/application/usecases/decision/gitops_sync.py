"""GitOps sync (R11, R9 S1/S2): a merged revert PR goes live when its controller would sync it.

For every execution `awaiting_sync` (the dispatcher merged its PRs): on the scenario clock, once every PR
of the step is due, the PR adapter applies it to the live world, `sync_confirmed` is recorded, the
execution becomes `applied` (applied_at = sync time) and the incident moves EXECUTING -> VERIFYING, so
the verifier measures from when the change was really live. A deny window is a hold, not a refusal:
`sync_skipped` is recorded once with the window end, and the sync runs when the window closes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Any, Protocol

from chabagan.application.ports.remediation import RemediationResult
from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.actions import _find_action
from chabagan.application.usecases.decision.dispatch import field_changes
from chabagan.domain.lifecycle import Incident, IncidentStatus, Stamp
from chabagan.domain.shared.events import EventType


class Clock(Protocol):
    def now(self, run_id: str | None = None) -> datetime: ...


class Syncing(Protocol):
    def sync(self, run_id: str, key: str, now: datetime) -> RemediationResult | None: ...
    def by_key(self, run_id: str, key: str) -> Any: ...


class GitOpsSync:
    def __init__(self, uow_factory: Callable[[], UnitOfWork], remediation: Syncing, clock: Clock) -> None:
        self.uow_factory = uow_factory
        self._remediation = remediation
        self._clock = clock

    def run_once(self) -> int:
        """One pass; returns how many steps went live."""
        with self.uow_factory() as uow:
            waiting = [e.id for e in uow.executions.with_status("awaiting_sync")]
        return sum(self._sync(eid) for eid in waiting)

    def _sync(self, execution_id: str) -> bool:
        with self.uow_factory() as uow:
            execution = uow.executions.get(execution_id)
            if execution is None or execution.status != "awaiting_sync":
                return False
            found = _find_action(uow.plans.for_incident(execution.context_id), execution.action_id)
            if found is None:
                return False
            action = found[1]
            history = uow.events.load(execution.context_id)
            incident = Incident.from_history(history)
            saved = incident.version
            now = self._clock.now(incident.run_id)
            by = Stamp(actor="gitops_sync", role="system", at=now)
            keys = [f"{execution.idempotency_key}:{f}" for f, _ in field_changes(action)]
            results = [self._remediation.sync(incident.run_id, k, now) for k in keys]
            went_live = False
            if all(r is not None and r.ok for r in results):
                prs = ", ".join(r.handle for r in results if r and r.handle)
                incident.record_action_event(
                    event_type=EventType.SYNC_CONFIRMED,
                    action_id=action.id,
                    note=f"{prs} synced to the cluster at {now.isoformat()}",
                    by=by,
                    pr=prs,
                    target=action.target,
                )
                uow.executions.save(replace(execution, status="applied", applied_at=now))
                if incident.status is IncidentStatus.EXECUTING:
                    incident.mark_executed(action_id=action.id, by=by)
                went_live = True
            elif not _recorded(history, action.id):
                for key in keys:
                    pr = self._remediation.by_key(incident.run_id, key)
                    if pr is not None and pr.status == "merged" and "deny sync window" in pr.sync_reason:
                        incident.record_action_event(
                            event_type=EventType.SYNC_SKIPPED,
                            action_id=action.id,
                            note=f"{pr.id}: {pr.sync_reason}",
                            by=by,
                            pr=pr.id,
                            controller=pr.sync_controller or "",
                            target=action.target,
                        )
                        break
            if incident.pending_events:
                uow.events.append(incident.id, list(incident.pending_events), expected_version=saved)
                uow.projection.update(incident)
            return went_live


def _recorded(history: list[Any], action_id: str) -> bool:
    return any(
        e.event_type is EventType.SYNC_SKIPPED and e.payload.get("action_id") == action_id for e in history
    )
