"""GET /telemetry/status — which telemetry path answers right now (14C-1) and our own query count (14C-3).

The UI shows the "Telemetry: backup path" banner from this. Owner: Ariful.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

router = APIRouter(tags=["platform"])


@router.get("/telemetry/status")
def telemetry_status(request: Request) -> dict[str, Any]:
    try:
        return dict(request.app.state.container.get("telemetry_status")())
    except Exception as err:  # status must answer whatever is broken
        return {"mode": "unknown", "path_in_use": "unknown", "error": type(err).__name__}
