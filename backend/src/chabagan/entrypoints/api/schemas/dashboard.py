"""Response shape of GET /dashboard/summary (BUILD_PLAN 6.5). Owner: Ariful.

Values the platform does not know yet are null, never a made-up "healthy" or 0.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class BurnWindow(BaseModel):
    window: str
    value: float | None


class ServiceBurn(BaseModel):
    short: BurnWindow
    long: BurnWindow
    tier_fired: int | None = None


class ServiceTile(BaseModel):
    """One monitored service (14B-1): rate, user-visible errors, burn with windows, budget, exclusions."""

    service: str
    run_id: str | None = None
    request_rate_per_s: float | None = None
    user_visible_error_rate: float | None = None
    burn: ServiceBurn
    budget_remaining_pct: float | None = None
    excluded: dict[str, int] = Field(default_factory=dict)  # rule id -> requests removed


class WorkerTile(BaseModel):
    healthy: bool | None = None
    heartbeat_age_s: float | None = None


class OutboxTile(BaseModel):
    depth: int | None = None
    oldest_age_s: float | None = None


class ActionsTile(BaseModel):
    succeeded: int | None = None
    failed: int | None = None


class ApiTile(BaseModel):
    request_rate_per_s: float | None = None
    p95_ms: float | None = None


class PlatformTiles(BaseModel):
    """The platform's own health (14B-2). Filled by A8; null until then."""

    worker: WorkerTile = Field(default_factory=WorkerTile)
    outbox: OutboxTile = Field(default_factory=OutboxTile)
    actions: ActionsTile = Field(default_factory=ActionsTile)
    api: ApiTile = Field(default_factory=ApiTile)


class AlertState(BaseModel):
    name: str
    state: str  # "firing" | "resolved"
    fired_at: str | None = None
    cleared_at: str | None = None


class DashboardSummary(BaseModel):
    generated_at: str
    telemetry_path: str | None = None
    read_only: bool | None = None
    ai_status: str | None = None
    services: list[ServiceTile]
    incidents: dict[str, int]
    platform: PlatformTiles
    alerts: list[AlertState]
