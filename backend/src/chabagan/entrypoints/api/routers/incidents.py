"""GET /incidents, GET /incidents/{id}, PATCH /incidents/{id} (plan 6.1)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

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
    svc: IncidentSvc,
    _: Viewer,
) -> dict[str, Any]:
    return load_detail(svc, incident_id)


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
