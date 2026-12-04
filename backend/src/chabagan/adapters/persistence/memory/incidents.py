"""In-memory incident projection and id counters (same behaviour as the PostgreSQL ones)."""

from __future__ import annotations

from typing import Any

from chabagan.domain.lifecycle import Incident, IncidentStatus
from chabagan.domain.shared.ids import prefixed_id

# Same columns as the PostgreSQL row; the ones not in the snapshot keep these defaults.
_DEFAULTS: dict[str, Any] = {
    "impact_severity": None,
    "autonomy_override": None,
    "plan_id": None,
    "processing_state": "queued",
    "ai_status": "ok",
    "budget_consumed": None,
    "budget_remaining": None,
    "recurrence_of": None,
}


class InMemoryIncidentProjection:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}

    def update(self, incident: Incident) -> None:
        snap = incident.snapshot()
        snap.pop("closures")
        snap["escalation_reasons"] = list(snap["escalation_reasons"])
        row = self.rows.get(incident.id, dict(_DEFAULTS))
        row.update(snap)
        self.rows[incident.id] = row

    def get(self, incident_id: str) -> dict[str, Any] | None:
        row = self.rows.get(incident_id)
        return dict(row) if row else None

    def find_open(self, run_id: str, group_key: str) -> str | None:
        candidates = [
            r
            for r in self.rows.values()
            if r["run_id"] == run_id
            and r["group_key"] == group_key
            and r["status"] != IncidentStatus.RESOLVED.value
        ]
        return max(candidates, key=lambda r: r["opened_at"])["id"] if candidates else None

    def list(
        self,
        *,
        status: str | None = None,
        severity: str | None = None,
        service: str | None = None,
        run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        wanted = {"status": status, "severity": severity, "service": service, "run_id": run_id}
        rows = [
            dict(r)
            for r in self.rows.values()
            if all(value is None or r[key] == value for key, value in wanted.items())
        ]
        return sorted(rows, key=lambda r: (r["opened_at"], r["id"]), reverse=True)


class InMemoryIdAllocator:
    def __init__(self) -> None:
        self.counters: dict[str, int] = {}

    def next(self, prefix: str) -> str:
        self.counters[prefix] = self.counters.get(prefix, 0) + 1
        return prefixed_id(prefix, self.counters[prefix])
