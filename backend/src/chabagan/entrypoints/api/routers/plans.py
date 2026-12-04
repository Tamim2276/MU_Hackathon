"""POST/GET /incidents/{id}/plans and PUT /plans/{id} (edit = new version) — plan 6.1, R4/R15."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from chabagan.domain.shared.errors import ValidationFailed
from chabagan.entrypoints.api.deps import PlanSvc
from chabagan.entrypoints.api.schemas.plans import PlanCreate, PlanEdit, plan_out
from chabagan.entrypoints.api.security import Principal, Viewer, require

router = APIRouter(tags=["plans"])
Approver = Annotated[Principal, Depends(require("approve_action"))]


@router.post("/incidents/{incident_id}/plans", status_code=201)
def create_plan(
    incident_id: str, body: PlanCreate, request: Request, svc: PlanSvc, who: Approver
) -> dict[str, Any]:
    if body.mechanism is None:
        body = _from_attribution(request, incident_id, body)
    if body.mechanism is None or body.target is None:
        raise ValidationFailed(
            "target", "a plan needs a target (or leave mechanism out to use the attribution)"
        )
    plan = svc.propose(
        incident_id,
        mechanism=body.mechanism,
        target=body.target,
        target_service=body.target_service,
        changes=[(c.field, c.previous, c.current) for c in body.changes],
        remediation_adapter=body.remediation_adapter or _default_adapter(request),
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


def _default_adapter(request: Request) -> str:
    try:
        return str(request.app.state.container.get("remediation_default"))
    except KeyError:
        return "simulated_cluster"


def _from_attribution(request: Request, incident_id: str, body: PlanCreate) -> PlanCreate:
    """Fill mechanism, target and changes from the attribution's plan_request (plan catalogue names)."""
    attribution = request.app.state.container.get("attributions").latest(incident_id)
    suggested = (attribution or {}).get("plan_request")
    if not suggested:
        raise ValidationFailed(
            "mechanism", "no attribution with a plan_request yet: send mechanism and target"
        )
    if attribution and attribution.get("decision") != "ATTRIBUTED":
        raise ValidationFailed(
            "mechanism",
            f"the cause is {attribution.get('decision')}: no automatic plan until a reviewer answers. "
            f"GET /incidents/{incident_id}/evidence-bundle lists what is missing",
        )
    fields = {**suggested, "remediation_adapter": body.remediation_adapter}
    return PlanCreate.model_validate(fields)
