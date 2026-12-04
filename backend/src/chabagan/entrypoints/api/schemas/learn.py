"""Request body of POST /corrections (R14)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CorrectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident_id: str
    target_kind: Literal["intent"] = "intent"
    pattern: str = Field(min_length=1, max_length=200)  # case-insensitive regex over change messages
    intent: Literal["deliberate", "mistake", "unclear"]
    rationale: str = Field(min_length=1)
