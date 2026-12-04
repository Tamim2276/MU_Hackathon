"""POST/GET /incidents/{id}/plans and PUT /plans/{id} (edit = new version) — plan 6.1, R4/R15."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from chabagan.entrypoints.api.deps import PlanSvc
from chabagan.entrypoints.api.schemas.plans import PlanCreate, PlanEdit, plan_out
from chabagan.entrypoints.api.security import Principal, Viewer, require

router = APIRouter(tags=["plans"])
Approver = Annotated[Principal, Depends(require("approve_action"))]


@router.post("/incidents/{incident_id}/plans", status_code=201)
def create_plan(incident_id: str, body: PlanCreate, svc: PlanSvc, who: Approver) -> dict[str, Any]:
    plan = svc.propose(
        incident_id,
        mechanism=body.mechanism,
        target=body.target,
        target_service=body.target_service,
        changes=[(c.field, c.previous, c.current) for c in body.changes],
        remediation_adapter=body.remediation_adapter,
        missing=body.missing,
        actor=who.actor,
        role=who.role,
    )
    return plan_out(plan)


@router.get("/incidents/{incident_id}/plans")
def list_plans(incident_id: str, svc: PlanSvc, _: Viewer) -> list[dict[str, Any]]:
    return [plan_out(p) for p in svc.for_incident(incident_id)]


@router.put("/plans/{plan_id}")
def edit_plan(plan_id: str, body: PlanEdit, svc: PlanSvc, who: Approver) -> dict[str, Any]:
    actions = [a.model_dump() for a in body.actions]
    return plan_out(svc.edit(plan_id, actions, actor=who.actor, role=who.role, rationale=body.rationale))
