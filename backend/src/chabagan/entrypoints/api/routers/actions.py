"""POST /incidents/{id}/actions (Idempotency-Key required), GET /incidents/{id}/executions (6.1, 6.4)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from chabagan.entrypoints.api.deps import Executor
from chabagan.entrypoints.api.schemas.incidents import iso_z
from chabagan.entrypoints.api.security import Principal, Viewer, require

router = APIRouter(tags=["actions"])


class ExecuteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: str


@router.post("/incidents/{incident_id}/actions")
def execute_action(
    incident_id: str,
    body: ExecuteIn,
    executor: Executor,
    who: Annotated[Principal, Depends(require("execute_action"))],
    idempotency_key: Annotated[str | None, Header()] = None,
) -> JSONResponse:
    outcome = executor.execute(
        incident_id,
        body.action_id,
        idempotency_key or "",
        actor=who.actor,
        role=who.role,
        body=body.model_dump(),
    )
    return JSONResponse(status_code=outcome.status_code, content=dict(outcome.body))


@router.get("/incidents/{incident_id}/executions")
def list_executions(incident_id: str, executor: Executor, _: Viewer) -> list[dict[str, Any]]:
    return [
        {
            "id": e.id,
            "action_id": e.action_id,
            "idempotency_key": e.idempotency_key,
            "status": e.status,
            "actor": e.actor,
            "adapter": e.adapter,
            "before_value": e.before_value,
            "after_value": e.after_value,
            "error": e.error,
            "queued_at": iso_z(e.queued_at),
            "applied_at": iso_z(e.applied_at),
        }
        for e in executor.executions(incident_id)
    ]
