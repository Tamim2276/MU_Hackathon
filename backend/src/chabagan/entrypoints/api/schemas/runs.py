"""Request bodies for the runs router."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: str = Field(min_length=1, max_length=64)
    reading: Literal["part1", "corrected", "advanced", "variant"] = "corrected"
    speed: float = Field(10.0, gt=0, le=1000)
    dataset: str = Field("bundled", min_length=1, max_length=64)  # C2: bundled, seed-<n>, upload-<id>


class AdvanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticks: int = Field(1, ge=1, le=10_000)
