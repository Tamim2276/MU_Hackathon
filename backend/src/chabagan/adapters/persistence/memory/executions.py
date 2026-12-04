"""In-memory ExecutionStore."""

from __future__ import annotations

from chabagan.domain.remediation.execution import Execution


class InMemoryExecutionStore:
    def __init__(self) -> None:
        self.items: dict[str, Execution] = {}

    def add(self, execution: Execution) -> None:
        if any(e.idempotency_key == execution.idempotency_key for e in self.items.values()):
            raise ValueError(f"execution for key {execution.idempotency_key} exists")
        self.items[execution.id] = execution

    def save(self, execution: Execution) -> None:
        self.items[execution.id] = execution

    def get(self, execution_id: str) -> Execution | None:
        return self.items.get(execution_id)

    def by_key(self, idempotency_key: str) -> Execution | None:
        return next((e for e in self.items.values() if e.idempotency_key == idempotency_key), None)

    def for_context(self, context_id: str) -> list[Execution]:
        return sorted(
            (e for e in self.items.values() if e.context_id == context_id), key=lambda e: e.queued_at
        )

    def with_status(self, status: str) -> list[Execution]:
        return sorted((e for e in self.items.values() if e.status == status), key=lambda e: e.queued_at)
