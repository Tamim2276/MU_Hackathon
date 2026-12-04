"""FastAPI dependencies that hand out objects from the composition root."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from chabagan.application.usecases.decision.incidents import IncidentService


def incident_service(request: Request) -> IncidentService:
    return request.app.state.container.get("incident_service")


IncidentSvc = Annotated[IncidentService, Depends(incident_service)]
