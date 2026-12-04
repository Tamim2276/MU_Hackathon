"""Request bodies for the slo and indicators routers.

Value checks (objective in (0, 1), known assumption, …) are done by the config validator so that every bad
value comes back as one §12 VALIDATION_FAILED body naming the field (ET-05).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SloPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)
    objective: Any = None
    window_days: Any = None
    budgeting_method: Any = None
    long_window_assumption: Any = None
    min_events_short: Any = None
    min_events_long: Any = None
    exclusions: dict[str, bool] | None = None  # {rule_id: enabled}

    def changes(self) -> dict[str, Any]:
        return {k: v for k, v in self.model_dump().items() if k != "reason" and v is not None}


class RecomputeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(min_length=1)
    service: str | None = None
