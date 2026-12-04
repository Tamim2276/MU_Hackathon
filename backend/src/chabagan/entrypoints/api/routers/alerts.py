"""GET /alerts — the three platform alerts with condition, window, recovery and fire/clear evidence (14B-3).

The API evaluates `worker_stalled` on every read (dead-man's switch): when the worker is dead nobody
else would notice, so the instance that answers records the alert firing. Owner: Ariful.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

router = APIRouter(tags=["platform"])


@router.get("/alerts")
def alerts(request: Request) -> dict[str, Any]:
    try:
        service = request.app.state.container.get("ops_service")
    except Exception as err:  # no SQL store (memory mode) or database down: say so, invent nothing
        return {"alerts": [], "episodes": [], "unavailable": f"alert store unavailable: {type(err).__name__}"}
    try:
        service.evaluate(only=["worker_stalled"])
        return dict(service.alerts_detail())
    except Exception as err:
        return {"alerts": [], "episodes": [], "unavailable": f"alert store unavailable: {type(err).__name__}"}
