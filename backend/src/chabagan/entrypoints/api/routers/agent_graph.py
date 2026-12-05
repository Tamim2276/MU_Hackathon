"""GET /agent/graph [Ragib] (final_moment_plan C1): the agent's allowed moves and its path, as a graph."""

from __future__ import annotations

import contextlib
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
         "role": e.role, "note": e.note, "at": e.at.isoformat() if e.at else None,
         "after": e.after if isinstance(e.after, dict) else {}}
        for e in c.get("incident_service").history(incident_id)
    ]  # fmt: skip
    _add_details(c, incident_id, events)
    return flow.graph(runs, routes, steps, incident.get("status"), events)


def _add_details(c: Any, incident_id: str, events: list[dict[str, Any]]) -> None:
    """What the worker or a person produced at each step (the history notes are often empty)."""
    att = None
    plans: list[Any] = []
    with contextlib.suppress(KeyError, AttributeError):
        att = c.get("attributions").latest(incident_id)
    with contextlib.suppress(KeyError, AttributeError):
        plans = list(c.get("plan_service").for_incident(incident_id))
    proposed = 0  # plans come in order: each plan_proposed / plan_edited (a re-plan) is the next plan
    for e in events:
        kind = e["event_type"]
        if kind in ("cause_attributed", "cause_declined", "attribution_confirmed", "attribution_corrected"):
            if att:
                e["detail"] = flow.describe_attribution(att)
        elif kind == "impact_assessed":
            sev = (e.get("after") or {}).get("severity")
            e["detail"] = f"{sev}: {e['note']}" if sev and e["note"] else (sev or e["note"])
        elif kind in ("plan_proposed", "plan_edited"):
            proposed += 1
        elif kind == "approval_requested" and plans:
            plan = plans[min(max(proposed, 1), len(plans)) - 1]
            a = plan.primary
            e["detail"] = flow.describe_plan(
                plan.id, plan.status, a.type, a.target, a.decision,
                [v.reason for v in a.verdicts if v.outcome != "pass"],
            )  # fmt: skip
