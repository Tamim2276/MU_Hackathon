"""POST /incidents/{id}/approvals: approve / reject / escalate one action by its exact arguments hash."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from chabagan.domain.shared.errors import NotFound
from chabagan.entrypoints.api.deps import PlanSvc
from chabagan.entrypoints.api.schemas.plans import ApprovalIn, plan_out
from chabagan.entrypoints.api.security import Principal, require

router = APIRouter(tags=["approvals"])


@router.post("/incidents/{incident_id}/approvals")
def decide(
    incident_id: str,
    body: ApprovalIn,
    svc: PlanSvc,
    who: Annotated[Principal, Depends(require("approve_action"))],
) -> dict[str, Any]:
    if svc.get(body.plan_id).incident_id != incident_id:
        raise NotFound("plan", body.plan_id)
    plan = svc.decide(
        body.plan_id,
        body.action_id,
        body.decision,
        body.args_hash,
        actor=who.actor,
        role=who.role,
        rationale=body.rationale,
    )
    return plan_out(plan)
