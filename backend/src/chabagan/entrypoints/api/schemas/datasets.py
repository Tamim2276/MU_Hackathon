"""Request body for the custom-incident form (contract C3)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class CustomChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    object_kind: str = Field(min_length=1, max_length=64)
    object_name: str = Field(min_length=1, max_length=128)
    field: str = Field(min_length=1, max_length=200)
    previous_value: str = Field(max_length=200)
    current_value: str = Field(max_length=200)
    author: str = Field(min_length=1, max_length=200)
    message: str = Field("", max_length=2000)


class CustomIncident(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    service: str = Field(min_length=1, max_length=64)
    problem: str = Field(min_length=1, max_length=64)
    error_percent: float = Field(gt=0, le=100)
    starts_after_seconds: int = Field(0, ge=0, le=240)
    requests_per_second: int = Field(100, ge=1, le=500)
    change: CustomChange
