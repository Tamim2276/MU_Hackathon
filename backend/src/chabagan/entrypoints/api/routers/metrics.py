"""GET /metrics (Prometheus exposition of the platform's own metrics) and the request middleware (R13).

`install(app)` adds a middleware that times every request: it feeds the Prometheus histogram
(chabagan_http_request_seconds{method,route,status}) and the per-minute stats that a background
flusher writes to the shared store every 10 s (own SLO, API rate and p95 tiles).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, FastAPI, Request, Response

log = logging.getLogger("ops")
router = APIRouter(tags=["platform"])

FLUSH_SECONDS = 10.0


def _get(container: Any, name: str) -> Any:
    try:
        return container.get(name)
    except Exception:  # not registered, or its database is down: metrics must never break requests
        return None


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request) -> Response:
    telemetry = _get(request.app.state.container, "self_telemetry")
    render = getattr(telemetry, "render", None)
    body = render() if callable(render) else b""
    return Response(content=body, media_type="text/plain; version=0.0.4; charset=utf-8")


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    return getattr(route, "path", None) or "unmatched"


def install(app: FastAPI) -> None:
    """Time every request and start the per-minute flusher. Called once by the app factory."""
    container = app.state.container

    @app.middleware("http")
    async def self_telemetry(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            seconds = time.perf_counter() - started
            if request.url.path != "/metrics":
                telemetry = _get(container, "self_telemetry")
                if telemetry is not None:
                    telemetry.observe(
                        "http_request_seconds",
                        seconds,
                        method=request.method,
                        route=_route_template(request),
                        status=str(status),
                    )
                stats = _get(container, "request_stats")
                if stats is not None:
                    stats.record(seconds * 1000, status)

    stop = threading.Event()

    def flush_forever() -> None:
        settings = _get(container, "settings")
        instance = getattr(settings, "instance_id", "local")
        while not stop.wait(FLUSH_SECONDS):
            stats, repo = _get(container, "request_stats"), _get(container, "ops_repository")
            if stats is None or repo is None:
                continue
            drained = stats.drain()
            try:
                repo.merge_minutes(instance, drained)
            except Exception:  # database down: put the minutes back and try again next time
                stats.requeue(drained)
                log.warning("platform_minutes flush failed; will retry", exc_info=True)

    threading.Thread(target=flush_forever, name="platform-minutes-flush", daemon=True).start()
    app.state.self_telemetry_stop = stop
