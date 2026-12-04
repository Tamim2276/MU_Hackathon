"""Learn (R14, Y10): GET /calibration, GET /corrections, POST /corrections (plan 6.1)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends

from chabagan.domain.shared.errors import DomainError
from chabagan.entrypoints.api.schemas.analysis_common import ContainerDep, fail, jsonable
from chabagan.entrypoints.api.schemas.learn import CorrectionIn
from chabagan.entrypoints.api.security import Principal, Viewer, require

router = APIRouter(tags=["learn"])


@router.get("/calibration")
def calibration(c: ContainerDep, _: Viewer, run_id: str | None = None) -> dict[str, Any]:
    """Attribution precision, correct abstention and evidence-path validity, with every judgement listed."""
    return jsonable(c.get("calibration").measure(run_id))


@router.get("/corrections")
def corrections(c: ContainerDep, _: Viewer) -> list[dict[str, Any]]:
    """Operator corrections and the later decisions they changed (`reused_by`)."""
    return jsonable(c.get("corrections").list())


@router.post("/corrections", status_code=201)
def record_correction(
    body: CorrectionIn,
    c: ContainerDep,
    who: Annotated[Principal, Depends(require("confirm_attribution"))],
) -> dict[str, Any]:
    """Record a correction (who, role, when, why); later intent judgements check it first."""
    try:
        cor = c.get("corrections").record(
            incident_id=body.incident_id,
            pattern=body.pattern,
            intent=body.intent,
            rationale=body.rationale,
            actor=who.actor,
            role=who.role,
            target_kind=body.target_kind,
        )
    except DomainError as err:
        fail(err)
    return jsonable(asdict(cor))
