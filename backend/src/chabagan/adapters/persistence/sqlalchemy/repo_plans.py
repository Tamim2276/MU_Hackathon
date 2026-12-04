"""PostgreSQL PlanStore (tables plans, plan_actions, approvals; plan 5.4)."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from chabagan.adapters.persistence.sqlalchemy.models.decisions import ApprovalRow, PlanActionRow, PlanRow
from chabagan.adapters.persistence.sqlalchemy.repo_events import _jsonable
from chabagan.domain.safety import (
    ApprovalRecord,
    AutonomyLevel,
    IdempotencyClass,
    LadderLevel,
    Plan,
    PlannedAction,
    Verdict,
)


def _action_row(plan_id: str, a: PlannedAction) -> PlanActionRow:
    return PlanActionRow(
        id=a.id,
        plan_id=plan_id,
        ord=a.order,
        type=a.type,
        target=a.target,
        params=_jsonable(dict(a.params)),
        args_hash=a.args_hash,
        ladder_level=a.ladder_level.value if a.ladder_level else None,
        idempotency_class=a.idempotency_class.value,
        reversible=a.reversible,
        reversibility=a.reversibility,
        blast_radius=_jsonable(dict(a.blast_radius)),
        required_autonomy=a.required_autonomy.value if a.required_autonomy else None,
        out_of_band=a.out_of_band,
        allowlisted=a.allowlisted,
        target_service=a.target_service,
        verdicts=[
            {"guard": v.guard, "outcome": v.outcome, "reason": v.reason, "facts": _jsonable(dict(v.facts))}
            for v in a.verdicts
        ],
        decision=a.decision,
        status=a.status,
    )


def _action(r: PlanActionRow) -> PlannedAction:
    return PlannedAction(
        id=r.id,
        order=r.ord,
        type=r.type,
        target=r.target,
        params=r.params,
        args_hash=r.args_hash,
        ladder_level=LadderLevel(r.ladder_level) if r.ladder_level else None,
        idempotency_class=IdempotencyClass(r.idempotency_class),
        reversible=r.reversible,
        reversibility=r.reversibility,
        required_autonomy=AutonomyLevel(r.required_autonomy) if r.required_autonomy else None,
        out_of_band=r.out_of_band,
        allowlisted=r.allowlisted,
        target_service=r.target_service,
        blast_radius=r.blast_radius or {},
        verdicts=tuple(Verdict(**v) for v in r.verdicts),
        decision=r.decision,
        status=r.status,
    )


class SqlPlanStore:
    def __init__(self, session: Session) -> None:
        self._s = session

    def save(self, plan: Plan) -> None:
        row = self._s.get(PlanRow, plan.id) or PlanRow(id=plan.id)
        row.incident_id, row.version, row.status = plan.incident_id, plan.version, plan.status
        row.created_by, row.edited_from, row.rationale = plan.created_by, plan.edited_from, plan.rationale
        row.created_at, row.approval_requested_at = plan.created_at, plan.approval_requested_at
        self._s.add(row)
        self._s.flush()
        self._s.execute(delete(PlanActionRow).where(PlanActionRow.plan_id == plan.id))
        self._s.add_all([_action_row(plan.id, a) for a in plan.actions])
        self._s.flush()

    def _plan(self, row: PlanRow) -> Plan:
        actions = self._s.scalars(
            select(PlanActionRow).where(PlanActionRow.plan_id == row.id).order_by(PlanActionRow.ord)
        )
        return Plan(
            id=row.id,
            incident_id=row.incident_id,
            version=row.version,
            actions=tuple(_action(a) for a in actions),
            status=row.status,
            created_by=row.created_by,
            created_at=row.created_at,
            rationale=row.rationale,
            edited_from=row.edited_from,
            approval_requested_at=row.approval_requested_at,
        )

    def get(self, plan_id: str) -> Plan | None:
        row = self._s.get(PlanRow, plan_id, populate_existing=True)
        return self._plan(row) if row else None

    def for_incident(self, incident_id: str) -> list[Plan]:
        rows = self._s.scalars(
            select(PlanRow).where(PlanRow.incident_id == incident_id).order_by(PlanRow.created_at)
        )
        return [self._plan(r) for r in rows]

    def awaiting_approval(self) -> list[Plan]:
        return [
            self._plan(r)
            for r in self._s.scalars(select(PlanRow).where(PlanRow.status == "awaiting_approval"))
        ]

    def add_approval(self, record: ApprovalRecord) -> None:
        self._s.add(
            ApprovalRow(
                plan_id=record.plan_id,
                action_id=record.action_id,
                args_hash=record.args_hash,
                decision=record.decision,
                actor=record.actor,
                role=record.role,
                rationale=record.rationale,
                created_at=record.created_at,
            )
        )
        self._s.flush()

    def approvals(self, plan_id: str) -> list[ApprovalRecord]:
        rows = self._s.scalars(
            select(ApprovalRow).where(ApprovalRow.plan_id == plan_id).order_by(ApprovalRow.id)
        )
        return [
            ApprovalRecord(
                r.plan_id,
                r.action_id or "",
                r.args_hash,
                r.decision,
                r.actor,
                r.role,
                r.rationale,
                r.created_at,
            )
            for r in rows
        ]
