"""Agent API [Ragib] (R15, plan 6.1): run, trajectory, stop, take over, autonomy, kill switch, answers."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from chabagan.domain.shared.errors import NotFound, ValidationFailed
from chabagan.entrypoints.api.security import Principal, Viewer, require

router = APIRouter(tags=["agent"])

Operator = Annotated[Principal, Depends(require("approve_action"))]
AutonomyChanger = Annotated[Principal, Depends(require("change_autonomy"))]
KillSwitcher = Annotated[Principal, Depends(require("kill_switch"))]
Answerer = Annotated[Principal, Depends(require("confirm_attribution"))]


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_steps: int | None = Field(default=None, ge=1, le=100)


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1)


class AutonomyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default: str | None = None
    per_action: dict[str, str] = Field(default_factory=dict)
    reason: str = Field(min_length=1)


class KillSwitchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool
    reason: str = Field(min_length=1)


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str = Field(min_length=1)


def _c(request: Request) -> Any:
    return request.app.state.container


def _run(request: Request, run_id: str) -> dict[str, Any]:
    run = _c(request).get("agent_store").get_run(run_id)
    if run is None:
        raise NotFound("agent run", run_id)
    return run


@router.post("/incidents/{incident_id}/agent/run")
def start_run(incident_id: str, request: Request, _: Operator, body: RunIn | None = None) -> dict[str, Any]:
    """Run the agent until it needs a human, escalates, finishes or hits its budget."""
    return _c(request).get("agent_runtime").run(incident_id, max_steps=(body.max_steps if body else None))


@router.get("/agent/runs")
def list_runs(request: Request, _: Viewer, incident_id: str | None = None) -> list[dict[str, Any]]:
    return _c(request).get("agent_store").runs(incident_id)


@router.get("/agent/runs/{run_id}/trajectory")
def trajectory(run_id: str, request: Request, _: Viewer) -> dict[str, Any]:
    store = _c(request).get("agent_store")
    run = _run(request, run_id)
    return {"run": run, "steps": store.steps(run_id), "route_decisions": store.routes(run_id)}


@router.post("/agent/runs/{run_id}/stop")
def stop_run(run_id: str, body: ReasonIn, request: Request, who: Operator) -> dict[str, Any]:
    run = _run(request, run_id)
    run.update(status="stopped", stop_reason=f"stopped by {who.actor}: {body.reason}")
    _c(request).get("agent_store").save_run(run)
    return run


@router.post("/agent/runs/{run_id}/takeover")
def take_over(run_id: str, body: ReasonIn, request: Request, who: Operator) -> dict[str, Any]:
    """A human owns the incident from now on: the agent refuses to run on it until released."""
    store = _c(request).get("agent_store")
    run = _run(request, run_id)
    store.set_owner(run["incident_id"], who.actor)
    run.update(status="taken_over", stop_reason=f"{who.actor} ({who.role}) took over: {body.reason}")
    store.save_run(run)
    return {"run": run, "owner": who.actor}


@router.post("/incidents/{incident_id}/agent/release")
def release(incident_id: str, request: Request, who: Operator) -> dict[str, Any]:
    _c(request).get("agent_store").set_owner(incident_id, None)
    return {"incident_id": incident_id, "owner": None, "released_by": who.actor}


@router.get("/agent/autonomy")
def get_autonomy(request: Request, _: Viewer) -> dict[str, Any]:
    return _c(request).get("autonomy").snapshot()


@router.put("/agent/autonomy")
def put_autonomy(body: AutonomyIn, request: Request, who: AutonomyChanger) -> dict[str, Any]:
    return (
        _c(request)
        .get("autonomy")
        .change(
            default=body.default,
            per_action=body.per_action,
            actor=who.actor,
            role=who.role,
            reason=body.reason,
        )
    )


@router.post("/agent/kill-switch")
def kill_switch(body: KillSwitchIn, request: Request, who: KillSwitcher) -> dict[str, Any]:
    return (
        _c(request)
        .get("autonomy")
        .set_kill_switch(on=body.on, actor=who.actor, role=who.role, reason=body.reason)
    )


@router.get("/incidents/{incident_id}/questions")
def questions(incident_id: str, request: Request, _: Viewer) -> list[dict[str, Any]]:
    return _c(request).get("agent_store").questions(incident_id)


@router.post("/incidents/{incident_id}/questions/{question_id}/answer")
def answer(
    incident_id: str, question_id: int, body: AnswerIn, request: Request, who: Answerer
) -> dict[str, Any]:
    c = _c(request)
    open_q = next((q for q in c.get("agent_store").questions(incident_id) if q["id"] == question_id), None)
    if open_q is None:
        raise NotFound("question", f"{incident_id}/{question_id}")
    if open_q.get("answer"):
        raise ValidationFailed("question_id", "this question was already answered")
    row = c.get("agent_store").answer(question_id, body.answer, who.actor, c.get("agent_core").d.now())
    incident = c.get("incident_service").get(incident_id) or {}
    if incident.get("status") == "NEEDS_REVIEW":
        c.get("incident_service").answer_review(incident_id, body.answer, who.actor, who.role)
    return {"question": row, "status": (c.get("incident_service").get(incident_id) or {}).get("status")}
