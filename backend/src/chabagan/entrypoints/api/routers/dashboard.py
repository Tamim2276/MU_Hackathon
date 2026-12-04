"""GET /dashboard/summary — the live dashboard (14B-1, 14B-2). Owner: Ariful.

The router only assembles data that other parts of the platform own, read from the
composition root (``request.app.state.container``):

* ``dashboard_data``  (Yeaser, Y4): zero-argument callable -> list of service tiles (ServiceTile shape)
* ``incident_counts`` (Ragib, R2):  zero-argument callable -> {"SEV-1": n, "SEV-2": n, ...}
* ``platform_tiles``  (Ariful, A8): zero-argument callable -> PlatformTiles shape
* ``alert_states``    (Ariful, A8): zero-argument callable -> list of AlertState shape

A provider that is not registered yet gives an empty / null section, so the page works
from the first commit and fills in as each part lands. Nothing is invented.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request

from chabagan.entrypoints.api.schemas.dashboard import DashboardSummary, PlatformTiles

log = logging.getLogger("dashboard")
router = APIRouter(tags=["dashboard"])

SEVERITIES = ("SEV-1", "SEV-2", "SEV-3", "UNATTRIBUTED")


def _provider(container: Any, name: str) -> Callable[[], Any] | None:
    """The registered zero-argument provider, or None when its owner has not registered it yet."""
    if container is None:
        return None
    try:
        return container.get(name)
    except KeyError:
        return None


def _call(container: Any, name: str, default: Any) -> Any:
    """Call a provider; if it fails (e.g. its database is down) the section is unknown, not invented."""
    try:
        provider = _provider(container, name)
        return default if provider is None else provider()
    except Exception:
        log.warning("dashboard provider %s failed; section left empty", name, exc_info=True)
        return default


def build_summary(container: Any, now: datetime) -> DashboardSummary:
    """Assemble the summary from whatever providers are registered."""
    counts = {sev: 0 for sev in SEVERITIES}
    counts.update(_call(container, "incident_counts", {}))
    return DashboardSummary(
        generated_at=now.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        services=_call(container, "dashboard_data", []),
        incidents=counts,
        platform=_call(container, "platform_tiles", PlatformTiles()),
        alerts=_call(container, "alert_states", []),
    )


@router.get("/dashboard/summary", response_model=DashboardSummary)
def dashboard_summary(request: Request) -> DashboardSummary:
    """Per-service tiles, incidents by severity, platform tiles and alerts. The UI polls it every 2 s."""
    container = getattr(request.app.state, "container", None)
    return build_summary(container, datetime.now(UTC))
