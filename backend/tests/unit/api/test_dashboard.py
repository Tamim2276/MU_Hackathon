"""A3 — GET /dashboard/summary assembles the 14B-1 tiles from registered providers."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from chabagan.entrypoints.api.app import create_app
from chabagan.entrypoints.api.routers.dashboard import build_summary
from chabagan.entrypoints.wiring import Container

# Corrected scenario B as the analysis side reports it (BUILD_PLAN 6.5): numbers live only in tests.
TILE_B = {
    "service": "payments-api",
    "run_id": "RUN-TEST",
    "request_rate_per_s": 100,
    "user_visible_error_rate": 0.0007,
    "burn": {
        "short": {"window": "5m", "value": 0.7},
        "long": {"window": "1h", "value": 0.7},
        "tier_fired": None,
    },
    "budget_remaining_pct": 99.99,
    "excluded": {"canary-route": 4242, "mesh-local-rate-limit": 0, "retried-attempt": 0},
}


def _client(container: Container | None) -> TestClient:
    app = create_app()
    if container is not None:
        app.state.container = container
    return TestClient(app)


def test_without_providers_the_page_still_answers_with_empty_sections() -> None:
    # An empty container: no provider registered (independent of any local database).
    body = _client(Container()).get("/dashboard/summary").json()
    assert body["services"] == []
    assert body["incidents"] == {"SEV-1": 0, "SEV-2": 0, "SEV-3": 0, "UNATTRIBUTED": 0}
    assert body["platform"]["worker"] == {"healthy": None, "heartbeat_age_s": None}  # unknown, not "healthy"
    assert body["alerts"] == []
    assert body["generated_at"].endswith("Z")


def test_service_tiles_show_rate_errors_burn_windows_budget_and_exclusions_per_rule() -> None:
    container = Container()
    container.provide("dashboard_data", lambda c: lambda: [TILE_B])
    container.provide("incident_counts", lambda c: lambda: {"SEV-2": 1})
    body = _client(container).get("/dashboard/summary").json()

    tile = body["services"][0]
    assert tile["user_visible_error_rate"] == 0.0007
    assert tile["burn"]["short"] == {"window": "5m", "value": 0.7}
    assert tile["burn"]["long"]["window"] == "1h"
    assert tile["excluded"]["canary-route"] == 4242
    assert tile["budget_remaining_pct"] == 99.99
    assert body["incidents"] == {"SEV-1": 0, "SEV-2": 1, "SEV-3": 0, "UNATTRIBUTED": 0}


def test_platform_tiles_and_alerts_come_from_their_providers() -> None:
    container = Container()
    container.provide(
        "platform_tiles",
        lambda c: (
            lambda: {
                "worker": {"healthy": True, "heartbeat_age_s": 3},
                "outbox": {"depth": 0, "oldest_age_s": 0},
            }
        ),
    )
    container.provide(
        "alert_states",
        lambda c: lambda: [{"name": "page_burn", "state": "firing", "fired_at": "2026-12-02T20:04:30Z"}],
    )
    body = _client(container).get("/dashboard/summary").json()
    assert body["platform"]["worker"]["healthy"] is True
    assert body["platform"]["actions"] == {"succeeded": None, "failed": None}
    assert body["alerts"][0]["state"] == "firing"


def test_generated_at_is_utc() -> None:
    now = datetime(2026, 12, 3, 2, 5, tzinfo=UTC)
    assert build_summary(None, now).generated_at == "2026-12-03T02:05:00Z"
