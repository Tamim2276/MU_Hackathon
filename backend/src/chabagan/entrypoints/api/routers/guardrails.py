"""Guardrails API [Ragib] (R16, plan 6.1): violations per layer, flagged injections, and two demo paths.

GET  /guardrails/violations                  rejected / flagged model outputs (layer, guard, detail)
GET  /guardrails/injections                  untrusted text that tried to instruct the AI (scenario Q)
POST /incidents/{id}/guardrails/scan         scan the incident's run now and record injection_flagged
POST /incidents/{id}/guardrails/check        run one model output through output -> tool -> policy -> budget
POST /incidents/{id}/guardrails/fault-replay replay llm-faults.json (scenario R): rejecting layer per output
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from chabagan.entrypoints.api.security import Principal, Viewer, require

router = APIRouter(tags=["guardrails"])

Operator = Annotated[Principal, Depends(require("replay_scenario"))]


class CheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    raw: str = Field(min_length=1, description="exactly what the model returned")
    source: str = "operator-test"


def _svc(request: Request) -> Any:
    return request.app.state.container.get("guardrail_service")


@router.get("/guardrails/violations")
def list_violations(request: Request, _: Viewer, incident_id: str | None = None) -> list[dict[str, Any]]:
    return _svc(request).violations(incident_id)


@router.get("/guardrails/injections")
def list_injections(
    request: Request, _: Viewer, run_id: str | None = None, incident_id: str | None = None
) -> list[dict[str, Any]]:
    return _svc(request).injections(run_id=run_id, incident_id=incident_id)


@router.post("/incidents/{incident_id}/guardrails/scan")
def scan(incident_id: str, request: Request, _: Operator) -> dict[str, Any]:
    svc = _svc(request)
    added = svc.flag_incident(incident_id)
    return {
        "incident_id": incident_id,
        "new_flags": added,
        "injections": svc.injections(incident_id=incident_id),
    }


@router.post("/incidents/{incident_id}/guardrails/check")
def check(incident_id: str, body: CheckIn, request: Request, _: Operator) -> dict[str, Any]:
    return _svc(request).check_proposal(incident_id, body.raw, source=body.source).as_dict()


@router.post("/incidents/{incident_id}/guardrails/fault-replay")
def fault_replay(incident_id: str, request: Request, _: Operator) -> dict[str, Any]:
    container = request.app.state.container
    path = container.get("settings").fixtures_path / "agentic" / "llm-faults.json"
    outputs = json.loads(path.read_text(encoding="utf-8"))["outputs"]
    rows = _svc(request).replay(incident_id, outputs)
    matched = sum(1 for r in rows if r["rejected_layer"] == r["expected_layer"] or r["allowed"])
    return {"incident_id": incident_id, "outputs": rows, "as_expected": matched == len(rows)}
