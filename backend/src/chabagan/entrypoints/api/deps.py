"""FastAPI dependencies that hand out objects from the composition root."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from chabagan.application.usecases.decision.actions import ActionExecutor
from chabagan.application.usecases.decision.incidents import IncidentService
from chabagan.application.usecases.decision.plans import PlanService


def incident_service(request: Request) -> IncidentService:
    return request.app.state.container.get("incident_service")


IncidentSvc = Annotated[IncidentService, Depends(incident_service)]


def plan_service(request: Request) -> PlanService:
    return request.app.state.container.get("plan_service")


PlanSvc = Annotated[PlanService, Depends(plan_service)]


def action_executor(request: Request) -> ActionExecutor:
    return request.app.state.container.get("action_executor")


Executor = Annotated[ActionExecutor, Depends(action_executor)]
