"""GET /incidents, GET /incidents/{id}, PATCH /incidents/{id} (plan 6.1)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from chabagan.application.usecases.decision.incidents import IncidentService
from chabagan.domain.shared.errors import NotFound, ValidationFailed
from chabagan.entrypoints.api.deps import IncidentSvc
from chabagan.entrypoints.api.schemas.incidents import IncidentPatch, incident_detail, incident_summary
from chabagan.entrypoints.api.security import Viewer, require

router = APIRouter(tags=["incidents"])


def load_detail(svc: IncidentService, incident_id: str) -> dict[str, Any]:
    row = svc.get(incident_id)
    if row is None:
        raise NotFound("incident", incident_id)
    return incident_detail(row)


@router.get("/incidents")
def list_incidents(
    svc: IncidentSvc,
    _: Viewer,
    severity: str | None = None,
    status: str | None = None,
    service: str | None = None,
    run_id: str | None = None,
) -> list[dict[str, Any]]:
    rows = svc.list(severity=severity, status=status, service=service, run_id=run_id)
    return [incident_summary(r) for r in rows]


@router.get("/incidents/{incident_id}")
def get_incident(
    incident_id: str,
    request: Request,
    svc: IncidentSvc,
    _: Viewer,
) -> dict[str, Any]:
    detail = load_detail(svc, incident_id)
    answered = _answered_by(request, incident_id)
    if answered:
        detail["processing"]["answered_by"] = answered
    return detail


def _answered_by(request: Request, incident_id: str) -> str | None:
    """Which reasoning adapter / model wrote the latest attribution (shown in the incident header, §7)."""
    container = getattr(request.app.state, "container", None)
    if container is None:
        return None
    try:
        att = container.get("attributions").latest(incident_id) or {}
    except Exception:  # analysis store not wired (API-only tests): the header just shows no AI step
        return None
    model = att.get("model") or att.get("reasoning_adapter")
    produced = att.get("produced_by")
    if model and produced and model not in produced:
        return f"{produced} ({model})"
    return produced or model or None


@router.patch("/incidents/{incident_id}")
def patch_incident(
    incident_id: str,
    body: IncidentPatch,
    svc: IncidentSvc,
    who: Viewer,
) -> dict[str, Any]:
    if body.severity is None and body.review_question is None:
        raise ValidationFailed("severity", "send `severity` with a `reason`, or a `review_question`")
    load_detail(svc, incident_id)  # 404 before 403 (validation order, plan 6.3)
    if body.severity is not None:
        require("change_severity")(who)
        svc.change_severity(incident_id, body.severity, body.reason or "", actor=who.actor, role=who.role)
    if body.review_question is not None:
        require("confirm_attribution")(who)
        svc.back_to_review(incident_id, body.review_question, actor=who.actor)
    return load_detail(svc, incident_id)
