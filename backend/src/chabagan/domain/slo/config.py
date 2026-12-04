"""SLO configuration as plain domain values (section 4.5 of BUILD_PLAN).

These objects are built from config/slo.yaml by the config adapter; the domain never
reads files. Nothing here is scenario-specific: objectives, rules and tiers all come
from configuration so a reviewer can change them without a code change (R1).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from chabagan.domain.shared.time import format_duration

# Match keys an exclusion rule may use, and how each one reads in describe().
MATCH_KEYS: dict[str, str] = {
    "is_canary": "is_canary = {v}",
    "mesh_rejected": "mesh_rejected = {v}",
    "attempt_number_gt": "attempt_number > {v}",
    "route": "route = {v}",
    "service": "service = {v}",
    "outcome": "outcome = {v}",
}
LONG_WINDOW_ASSUMPTIONS = ("sustained", "clean_prior", "require_data")
BUDGETING_METHODS = ("occurrences", "timeslices")
TIER_ACTIONS = ("page", "ticket")


def _show(value: Any) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


@dataclass(frozen=True)
class ExclusionRule:
    """One exclusion (Specification): which request observations it removes from the SLI."""

    id: str
    enabled: bool
    match: dict[str, Any]

    def matches(self, obs: Any) -> bool:
        """True when every condition in `match` holds for the observation (rule enabled or not)."""
        for key, want in self.match.items():
            if key == "attempt_number_gt":
                if not getattr(obs, "attempt_number", 0) > int(want):
                    return False
            elif getattr(obs, key, None) != want:
                return False
        return True

    def describe(self) -> str:
        """Human-readable rule, e.g. "canary-route: is_canary = true"."""
        parts = [MATCH_KEYS[k].format(v=_show(v)) for k, v in self.match.items()]
        return f"{self.id}: " + " and ".join(parts)


@dataclass(frozen=True)
class Tier:
    """A burn-rate ladder tier: fires when the long AND the short window both burn >= factor."""

    tier: int
    long: timedelta
    short: timedelta
    factor: float
    action: str  # "page" | "ticket"

    def label(self) -> str:
        windows = f"{format_duration(self.long)} + {format_duration(self.short)}"
        return f"tier {self.tier}: {windows} >= {self.factor:g}x"


@dataclass(frozen=True)
class LatencySlo:
    route: str
    threshold_ms: int
    bad_minute_share: float
    objective: float
    budgeting: str


@dataclass(frozen=True)
class SloConfig:
    """The objective, exclusions and ladder for one service (field names are the team contract)."""

    service: str
    objective: float
    window_days: int
    budgeting: str
    exclusions: list[ExclusionRule]
    ladder: list[Tier]
    long_window_assumption: str
    latency: LatencySlo | None
    min_events_short: int
    min_events_long: int
    edge_path: bool = True
    measured_at: str | None = None

    @property
    def allowed_error_rate(self) -> float:
        """The error rate the objective permits: 1 - objective (0.001 at 99.9%)."""
        return 1.0 - self.objective


@dataclass(frozen=True)
class SloConfigSet:
    """Everything in config/slo.yaml: one SloConfig per service plus shared analysis settings."""

    reading: str
    requests_per_second: float
    services: dict[str, SloConfig]
    severity_subset_kinds: list[str] = field(default_factory=list)
    detector_tick_seconds: int = 30
    group_window_seconds: int = 120
    max_queries_per_cycle: int = 50
    display_offset: str = "+06:00"

    def for_service(self, service: str) -> SloConfig:
        """Return the service's config. An unknown service is an error, never a near match (section 8)."""
        if service not in self.services:
            raise KeyError(f"no SLO configured for service {service!r}; known: {sorted(self.services)}")
        return self.services[service]
