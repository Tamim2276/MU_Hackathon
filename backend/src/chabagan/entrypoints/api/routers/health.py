"""/healthz (alive), /readyz (dependencies, 503 with reasons) and /system/status (14A-1, 14C-2, plan 6.1).

Readiness reflects dependency state, not just "process alive": the event store and audit trail must be
writable (Ragib's `decision_status` probe). /system/status stays readable while dependencies are down.
"""

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness only. Readiness with dependency checks is /readyz."""
    return {"status": "ok"}


@router.get("/readyz")
def readyz(request: Request) -> JSONResponse:
    flags = _decision_flags(request)
    reasons = (
        [] if flags.get("event_store_writable") else [flags.get("read_only_reason") or "event store down"]
    )
    body = {"status": "ready" if not reasons else "not_ready", "reasons": reasons, "checks": flags}
    return JSONResponse(status_code=200 if not reasons else 503, content=body)


@router.get("/system/status")
def system_status(request: Request) -> dict[str, Any]:
    container = request.app.state.container
    settings = _get(container, "settings")
    flags = _decision_flags(request)
    live = _get(container, "autonomy")  # operator changes (kill switch, levels) apply immediately
    autonomy = (
        live.snapshot()
        if live is not None
        else ((_get(container, "agent_config") or {}).get("autonomy", {}) or {})
    )
    return {
        "instance_id": getattr(settings, "instance_id", "local"),
        "app_version": getattr(settings, "app_version", "unknown"),
        "event_store_writable": flags.get("event_store_writable"),
        "read_only": flags.get("read_only"),
        "read_only_reason": flags.get("read_only_reason"),
        "outbox": flags.get("outbox"),
        "kill_switch": bool(autonomy.get("kill_switch", False)),
        "autonomy_default": autonomy.get("default"),
        "worker_heartbeat_age_s": None,
        "ai": _ai_status(container),
        **_ops_block(container),
    }


def _ops_block(container: Any) -> dict[str, Any]:
    """Worker heartbeat age, own SLO and alert states (A8); empty when the ops store is unavailable."""
    service = _get(container, "ops_service")
    if service is None:
        return {}
    try:
        return dict(service.status_block())
    except Exception as err:  # status must stay readable whatever is broken
        return {"ops_error": type(err).__name__}


def _ai_status(container: Any) -> dict[str, Any] | None:
    """The reasoning chain (Gemini Live -> rules): breakers, last answer and its model, recent fallbacks."""
    guarded = _get(container, "guarded_reasoning")
    status = getattr(guarded, "status", None)
    try:
        return status() if callable(status) else None
    except Exception as err:  # status must stay readable whatever is broken
        return {"state": "unknown", "error": str(err)}


def _decision_flags(request: Request) -> dict[str, Any]:
    status = _get(request.app.state.container, "decision_status")
    if status is None:
        return {
            "event_store_writable": False,
            "read_only": True,
            "read_only_reason": "decision side not wired",
        }
    try:
        return dict(status.flags())
    except Exception as err:  # readiness must answer, whatever is broken
        return {"event_store_writable": False, "read_only": True, "read_only_reason": str(err)}


def _get(container: Any, name: str) -> Any:
    try:
        return container.get(name)
    except Exception:  # not registered, or its factory failed (e.g. no database): treat as absent
        return None
