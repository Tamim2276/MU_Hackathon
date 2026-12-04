"""ActionExecutor (R4 S1): one shared path for executing an approved action (plan 6.3, 6.4).

Validation order, exactly: identifiers -> idempotency -> approval -> state -> fail-closed.
Idempotency comes before state, so a retry after the incident moved on still gets
200 + the original outcome (ET-54). The first request stores 202 + the execution id,
records a queued execution and an outbox message in ONE transaction; the side effect
happens in the worker (dispatcher, R4 S2). A replay records `action_replayed`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from chabagan.application.ports.events import ConcurrencyConflict
from chabagan.application.ports.idempotency import StoredResponse
from chabagan.application.ports.uow import UnitOfWork
from chabagan.domain.lifecycle import Incident, IncidentStatus, Stamp
from chabagan.domain.remediation.execution import Execution
from chabagan.domain.safety import Plan, PlannedAction
from chabagan.domain.shared.errors import (
    ApprovalMissing,
    IdempotencyKeyReused,
    InvalidTransition,
    NotFound,
    RecentHumanChange,
    RefusedByGuard,
    ValidationFailed,
)

EXECUTE_TOPIC = "execute"
APPROVER_ROLES = "sre_oncall or platform_engineer"


class Clock(Protocol):
    def now(self, run_id: str | None = None) -> datetime: ...


@dataclass(frozen=True)
class ExecutionOutcome:
    status_code: int  # 202 first time, 200 replay
    body: Mapping[str, Any]
    replayed: bool


def request_hash(context_id: str, body: Mapping[str, Any]) -> str:
    canonical = json.dumps({"context": context_id, "body": body}, sort_keys=True, default=str)
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


def _find_action(plans: list[Plan], action_id: str) -> tuple[Plan, PlannedAction] | None:
    for plan in reversed(plans):  # newest plan version first
        action = plan.action(action_id)
        if action is not None:
            return plan, action
    return None


def _check_approval(action: PlannedAction, plan: Plan, status: str) -> None:
    """The four 409s are distinguishable (ET-55)."""
    refusal = next((v for v in action.verdicts if v.outcome == "refuse"), None)
    if refusal is not None:
        raise RefusedByGuard(refusal.guard, refusal.reason)
    if action.decision == "allow" and plan.status == "approved":
        return
    recent = next((v for v in action.verdicts if v.guard == "human_recency" and v.outcome == "hold"), None)
    if recent is not None and recent.facts:
        raise RecentHumanChange(
            principal=str(recent.facts.get("principal")),
            changed_at=datetime.fromisoformat(str(recent.facts.get("changed_at"))),
            current_status=status,
        )
    raise ApprovalMissing(action.id, approver_role=APPROVER_ROLES, current_status=status)


class ActionExecutor:
    def __init__(
        self, uow_factory: Callable[[], UnitOfWork], clock: Clock, adapter_name: str = "simulated_cluster"
    ):
        self.uow_factory = uow_factory
        self._clock = clock
        self._adapter = adapter_name

    def execute(
        self,
        incident_id: str,
        action_id: str,
        idempotency_key: str,
        *,
        actor: str,
        role: str,
        body: Mapping[str, Any] | None = None,
    ) -> ExecutionOutcome:
        if not idempotency_key or not idempotency_key.strip():
            raise ValidationFailed("Idempotency-Key", "the header is required")
        req_hash = request_hash(incident_id, body if body is not None else {"action_id": action_id})
        for attempt in range(5):  # parallel replays may race on the history stream; reload and retry
            try:
                return self._execute(incident_id, action_id, idempotency_key, req_hash, actor, role)
            except ConcurrencyConflict:
                if attempt == 4:
                    raise
        raise AssertionError("unreachable")

    def _execute(
        self, incident_id: str, action_id: str, idempotency_key: str, req_hash: str, actor: str, role: str
    ) -> ExecutionOutcome:
        with self.uow_factory() as uow:
            # 1. identifiers
            history = uow.events.load(incident_id)
            if not history:
                raise NotFound("incident", incident_id)
            incident = Incident.from_history(history)
            saved = incident.version
            found = _find_action(uow.plans.for_incident(incident_id), action_id)
            if found is None:
                raise NotFound("action", action_id)
            plan, action = found
            by = Stamp(actor=actor, role=role, at=self._clock.now(incident.run_id))
            # 2. idempotency (before state, ET-54)
            stored = uow.idempotency.get(idempotency_key)
            if stored is not None:
                return self._replay(uow, incident, saved, action_id, idempotency_key, req_hash, stored, by)
            # 3. approval, 4. state
            _check_approval(action, plan, incident.status.value)
            if incident.status is not IncidentStatus.EXECUTING:
                raise InvalidTransition(current=incident.status.value, attempted="execute action")
            # 5. fail closed: never act without a writable audit trail (14C-2)
            uow.events.probe()
            execution_id = uow.ids.next("EXE")
            response = StoredResponse(
                status_code=202,
                body={
                    "execution_id": execution_id,
                    "action_id": action_id,
                    "status": "queued",
                    "idempotency_key": idempotency_key,
                },
                request_hash=req_hash,
            )
            if not uow.idempotency.put(idempotency_key, "execute_action", req_hash, response):
                stored = uow.idempotency.get(idempotency_key)  # a parallel request won the race (ET-53)
                assert stored is not None
                return self._replay(uow, incident, saved, action_id, idempotency_key, req_hash, stored, by)
            uow.executions.add(
                Execution(
                    id=execution_id,
                    context_kind="incident",
                    context_id=incident_id,
                    action_id=action_id,
                    idempotency_key=idempotency_key,
                    request_hash=req_hash,
                    actor=actor,
                    status="queued",
                    adapter=self._adapter,
                    queued_at=by.at,
                )
            )
            uow.outbox.enqueue(
                EXECUTE_TOPIC,
                idempotency_key,
                {
                    "execution_id": execution_id,
                    "incident_id": incident_id,
                    "plan_id": plan.id,
                    "action_id": action_id,
                },
            )
            return ExecutionOutcome(202, dict(response.body), replayed=False)

    @staticmethod
    def _replay(
        uow: UnitOfWork,
        incident: Incident,
        saved: int,
        action_id: str,
        key: str,
        req_hash: str,
        stored: StoredResponse,
        by: Stamp,
    ) -> ExecutionOutcome:
        if stored.request_hash != req_hash:
            raise IdempotencyKeyReused(key)
        incident.record_replay(action_id=action_id, idempotency_key=key, by=by)
        uow.events.append(incident.id, list(incident.pending_events), expected_version=saved)
        uow.projection.update(incident)
        return ExecutionOutcome(200, dict(stored.body), replayed=True)

    def executions(self, incident_id: str) -> list[Execution]:
        with self.uow_factory() as uow:
            if uow.projection.get(incident_id) is None:
                raise NotFound("incident", incident_id)
            return uow.executions.for_context(incident_id)
