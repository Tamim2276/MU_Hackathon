"""IndicatorSnapshot (BUILD_PLAN 4.5): what one SLI evaluation shows, with the config version it used."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from chabagan.domain.slo.burn import Budget, TierResult
from chabagan.domain.slo.sli import ExclusionResult


@dataclass(frozen=True)
class IndicatorSnapshot:
    run_id: str
    service: str
    kind: str  # "availability" | "latency" | "merchant" | "route"
    subject: str | None
    as_of: datetime
    path: str  # "requests" | "metrics" | "counters"
    objective: float
    sli: float | None
    error_rate: float | None
    totals: dict[str, Any]
    exclusions: list[ExclusionResult]
    single_window_burn: dict[str, Any]
    tiers: list[TierResult]
    assumption: dict[str, Any]
    budget: Budget | None
    other_path: dict[str, Any]
    decision: dict[str, Any]
    no_data: bool
    config_version: int | None = None
    id: int | None = None
    gaps: list[str] = field(default_factory=list)
    query: str = ""

    @property
    def fired_tiers(self) -> list[int]:
        return [t.tier for t in self.tiers if t.fired]

    @property
    def pages(self) -> bool:
        return bool(self.decision.get("page"))

    def with_id(self, snapshot_id: int) -> IndicatorSnapshot:
        return replace(self, id=snapshot_id)
