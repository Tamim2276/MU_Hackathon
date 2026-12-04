"""POST /incidents/{id}/attribution: confirm, correct or decline the proposed cause (plan 6.1)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from chabagan.domain.shared.errors import ValidationFailed
from chabagan.entrypoints.api.deps import IncidentSvc
from chabagan.entrypoints.api.routers.incidents import load_detail
from chabagan.entrypoints.api.schemas.attribution import AttributionDecision
from chabagan.entrypoints.api.security import Principal, require

router = APIRouter(tags=["attribution"])


@router.post("/incidents/{incident_id}/attribution")
def decide_attribution(
    incident_id: str,
    body: AttributionDecision,
    svc: IncidentSvc,
    who: Annotated[Principal, Depends(require("confirm_attribution"))],
) -> dict[str, Any]:
    load_detail(svc, incident_id)
    if body.decision == "confirm":
        svc.confirm_attribution(incident_id, actor=who.actor, role=who.role, note=body.note)
    elif body.decision == "correct":
        if body.corrected is None:
            raise ValidationFailed("corrected", "a correction needs the corrected attribution")
        svc.correct_attribution(
            incident_id, body.corrected.model_dump(), actor=who.actor, role=who.role, rationale=body.rationale
        )
    else:
        svc.decline_attribution(incident_id, body.reason, body.missing, actor=who.actor, role=who.role)
    return load_detail(svc, incident_id)
