"""Request body of POST /incidents/{id}/attribution."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class FieldChangeIn(BaseModel):
    field: str
    previous: str
    current: str


class RuledOutIn(BaseModel):
    candidate: str
    reason: str
    evidence_refs: list[str] = Field(default_factory=list)


class CorrectedAttributionIn(BaseModel):
    id: str
    object_name: str
    changes: list[FieldChangeIn] = Field(min_length=1)
    ruled_out: list[RuledOutIn] = Field(default_factory=list)


class AttributionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["confirm", "correct", "decline"]
    note: str = ""
    rationale: str = ""
    reason: str = ""
    missing: list[str] = Field(default_factory=list)
    corrected: CorrectedAttributionIn | None = None
