"""UnitOfWork port (plan 4.6): commit on success, roll back on error."""

from __future__ import annotations

from typing import Any, Protocol

from chabagan.application.ports.events import EventStore
from chabagan.application.ports.idempotency import IdempotencyStore
from chabagan.application.ports.outbox import Outbox
from chabagan.domain.lifecycle import Incident
from chabagan.domain.remediation.execution import Execution
from chabagan.domain.safety import ApprovalRecord, Plan


class IncidentReadModel(Protocol):
    """The `incidents` projection: fast reads, rebuildable from history."""

    def update(self, incident: Incident) -> None: ...
    def get(self, incident_id: str) -> dict[str, Any] | None: ...
    def find_open(self, run_id: str, group_key: str) -> str | None: ...  # newest not RESOLVED
    def list(
        self,
        *,
        status: str | None = None,
        severity: str | None = None,
        service: str | None = None,
        run_id: str | None = None,
    ) -> list[dict[str, Any]]: ...  # newest first


class IdAllocator(Protocol):
    def next(self, prefix: str) -> str: ...  # "INC" -> "INC-0001", then "INC-0002", ...


class PlanStore(Protocol):
    def save(self, plan: Plan) -> None: ...  # insert or replace the plan and its actions
    def get(self, plan_id: str) -> Plan | None: ...
    def for_incident(self, incident_id: str) -> list[Plan]: ...  # oldest first
    def awaiting_approval(self) -> list[Plan]: ...
    def add_approval(self, record: ApprovalRecord) -> None: ...
    def approvals(self, plan_id: str) -> list[ApprovalRecord]: ...


class ExecutionStore(Protocol):
    def add(self, execution: Execution) -> None: ...
    def save(self, execution: Execution) -> None: ...  # update status / values
    def get(self, execution_id: str) -> Execution | None: ...
    def by_key(self, idempotency_key: str) -> Execution | None: ...
    def for_context(self, context_id: str) -> list[Execution]: ...
    def with_status(self, status: str) -> list[Execution]: ...


class UnitOfWork(Protocol):
    events: EventStore
    outbox: Outbox
    idempotency: IdempotencyStore
    projection: IncidentReadModel
    ids: IdAllocator
    plans: PlanStore
    executions: ExecutionStore

    def __enter__(self) -> UnitOfWork: ...
    def __exit__(self, *exc: Any) -> None: ...
