"""GET /agent/graph [Ragib] (final_moment_plan C1): the agent's allowed moves and its path, as a graph."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from chabagan.domain.agent import flow
from chabagan.domain.shared.errors import NotFound
from chabagan.entrypoints.api.security import Viewer

router = APIRouter(tags=["agent"])


@router.get("/agent/graph")
def agent_graph(request: Request, _: Viewer, incident_id: str | None = None) -> dict[str, Any]:
    """The map of allowed moves; with `incident_id`, also every move the agent made on that incident."""
    c = request.app.state.container
    if incident_id is None:
        return flow.graph()
    incident = c.get("incident_service").get(incident_id)
    if incident is None:
        raise NotFound("incident", incident_id)
    store = c.get("agent_store")
    runs = store.runs(incident_id)
    routes = {r["id"]: store.routes(r["id"]) for r in runs}
    steps = {r["id"]: store.steps(r["id"]) for r in runs}
    events = [
        {"seq": e.seq, "event_type": str(getattr(e.event_type, "value", e.event_type)), "actor": e.actor,
         "role": e.role, "note": e.note, "at": e.at.isoformat() if e.at else None}
        for e in c.get("incident_service").history(incident_id)
    ]  # fmt: skip
    return flow.graph(runs, routes, steps, incident.get("status"), events)
