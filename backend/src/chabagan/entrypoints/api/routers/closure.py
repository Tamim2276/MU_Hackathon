"""Closure and hand-over (plan 6.1): close, reopen, escalate, resume, and the escalation evidence bundle.

Close moves the incident to RESOLVED (the final state) and answers 409 VERIFICATION_MISSING until a recovery
verification is recorded. Every transition goes through `IncidentService`, so it lands in the history.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from chabagan.entrypoints.api.deps import Executor, IncidentSvc, PlanSvc
from chabagan.entrypoints.api.routers.actions import list_executions
from chabagan.entrypoints.api.routers.incidents import load_detail
from chabagan.entrypoints.api.schemas.history import history_entry
from chabagan.entrypoints.api.schemas.plans import plan_out
from chabagan.entrypoints.api.security import Principal, Viewer, require

router = APIRouter(tags=["closure"])
Closer = Annotated[Principal, Depends(require("close_incident"))]
Reopener = Annotated[Principal, Depends(require("reopen_incident"))]
Operator = Annotated[Principal, Depends(require("approve_action"))]  # a human who may act on the incident


class ClosureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = ""


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1)


@router.post("/incidents/{incident_id}/closure")
def close_incident(
    incident_id: str, body: ClosureIn, request: Request, svc: IncidentSvc, who: Closer
) -> dict[str, Any]:
    load_detail(svc, incident_id)
    row = svc.get(incident_id) or {}
    budget = closure_budget(request.app.state.container, row.get("run_id"), row.get("service"))
    svc.close(incident_id, actor=who.actor, role=who.role, note=body.note, budget=budget)
    return load_detail(svc, incident_id)


def closure_budget(container: Any, run_id: str | None, service: str | None) -> dict[str, Any] | None:
    """Error budget this incident consumed, from the latest indicator snapshot of its service (plan 4.13)."""
    if not run_id or not service:
        return None
    try:
        snap = container.get("snapshots").latest(run_id, service) or {}
    except KeyError:  # analysis side not wired in this deployment
        return None
    budget = snap.get("budget") or {}
    keys = ("consumed", "consumed_pct", "remaining_pct", "allowed_failures")
    return {k: budget[k] for k in keys if k in budget} | {"snapshot_id": snap.get("id")} if budget else None


@router.post("/incidents/{incident_id}/reopen")
def reopen_incident(incident_id: str, body: ReasonIn, svc: IncidentSvc, who: Reopener) -> dict[str, Any]:
    load_detail(svc, incident_id)
    svc.reopen(incident_id, actor=who.actor, role=who.role, reason=body.reason)
    return load_detail(svc, incident_id)


@router.post("/incidents/{incident_id}/escalate")
def escalate_incident(incident_id: str, body: ReasonIn, svc: IncidentSvc, who: Operator) -> dict[str, Any]:
    load_detail(svc, incident_id)
    svc.escalate(incident_id, reason=body.reason, actor=who.actor)
    return load_detail(svc, incident_id)


@router.post("/incidents/{incident_id}/resume")
def resume_incident(incident_id: str, body: ReasonIn, svc: IncidentSvc, who: Operator) -> dict[str, Any]:
    load_detail(svc, incident_id)
    svc.resume(incident_id, actor=who.actor, role=who.role, reason=body.reason)
    return load_detail(svc, incident_id)


@router.get("/incidents/{incident_id}/evidence-bundle")
def evidence_bundle(
    incident_id: str,
    request: Request,
    svc: IncidentSvc,
    plans: PlanSvc,
    executor: Executor,
    who: Viewer,
) -> dict[str, Any]:
    """Everything a human needs to take over: incident, cause (or what is missing), impact, plans, history."""
    detail = load_detail(svc, incident_id)
    container = request.app.state.container
    attribution = _latest(container, "attributions", incident_id)
    return {
        "incident": detail,
        "attribution": attribution,
        "missing": list((attribution or {}).get("missing") or []),
        "impact": _latest(container, "impacts", incident_id),
        "plans": [plan_out(p) for p in plans.for_incident(incident_id)],
        "executions": list_executions(incident_id, executor, who),
        "history": [history_entry(e) for e in svc.history(incident_id)],
    }


def _latest(container: Any, store: str, incident_id: str) -> dict[str, Any] | None:
    try:
        return container.get(store).latest(incident_id)
    except KeyError:  # the store is not wired in this deployment
        return None
