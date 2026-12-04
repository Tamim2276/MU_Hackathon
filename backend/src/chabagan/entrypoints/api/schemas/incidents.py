"""Request bodies and response shapes for the incidents router (plan 6.5)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


def iso_z(value: datetime | None) -> str | None:
    """ISO 8601 in UTC with a trailing Z, as the UI expects."""
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


class IncidentPatch(BaseModel):
    """Change severity (with a reason) or send the incident back to review with one question."""

    model_config = ConfigDict(extra="forbid")

    severity: str | None = None
    reason: str | None = None
    review_question: str | None = None


def incident_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "run_id": row["run_id"],
        "service": row["service"],
        "summary": row["summary"],
        "status": row["status"],
        "severity": row["severity"],
        "opened_at": iso_z(row["opened_at"]),
        "updated_at": iso_z(row["updated_at"]),
    }


def incident_detail(row: dict[str, Any]) -> dict[str, Any]:
    """The 6.5 incident shape; parts owned by later tasks are empty until those tasks fill them."""
    return {
        "id": row["id"],
        "run_id": row["run_id"],
        "service": row["service"],
        "group_key": row["group_key"],
        "summary": row["summary"],
        "status": row["status"],
        "severity": row["severity"],
        "severity_reason": row["severity_reason"],
        "processing": {
            "state": row["processing_state"],
            "ai_status": row["ai_status"],
            "answered_by": None,
            "fallback_from": None,
        },
        "autonomy_level": row["autonomy_override"],
        "indicator": None,
        "attribution": {"id": row["attribution_id"]} if row["attribution_id"] else None,
        "impact": None,
        "plan": {"id": row["plan_id"]} if row["plan_id"] else None,
        "executions": [],
        "verification": None,
        "closure": None,
        "escalation_reasons": list(row["escalation_reasons"]),
        "reopen_count": row["reopen_count"],
        "budget": {"consumed": row["budget_consumed"], "remaining": row["budget_remaining"]},
        "version": row["version"],
        "opened_at": iso_z(row["opened_at"]),
        "updated_at": iso_z(row["updated_at"]),
        "closed_at": iso_z(row["closed_at"]),
    }
