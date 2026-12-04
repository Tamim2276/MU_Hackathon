"""In-memory PlanStore."""

from __future__ import annotations

from chabagan.domain.safety import ApprovalRecord, Plan


class InMemoryPlanStore:
    def __init__(self) -> None:
        self.items: dict[str, Plan] = {}
        self.records: dict[str, list[ApprovalRecord]] = {}

    def save(self, plan: Plan) -> None:
        self.items[plan.id] = plan

    def get(self, plan_id: str) -> Plan | None:
        return self.items.get(plan_id)

    def for_incident(self, incident_id: str) -> list[Plan]:
        return sorted(
            (p for p in self.items.values() if p.incident_id == incident_id), key=lambda p: p.created_at
        )

    def awaiting_approval(self) -> list[Plan]:
        return [p for p in self.items.values() if p.status == "awaiting_approval"]

    def add_approval(self, record: ApprovalRecord) -> None:
        self.records[record.plan_id] = [*self.records.get(record.plan_id, []), record]

    def approvals(self, plan_id: str) -> list[ApprovalRecord]:
        return list(self.records.get(plan_id, []))
