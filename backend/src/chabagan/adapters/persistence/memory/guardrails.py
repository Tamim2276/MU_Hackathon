"""In-memory GuardrailLog (tests and memory:// runs)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


class InMemoryGuardrailLog:
    def __init__(self) -> None:
        self._violations: list[dict[str, Any]] = []
        self._injections: list[dict[str, Any]] = []
        self._scanned: set[str] = set()

    @staticmethod
    def _stamp(row: dict[str, Any], rid: int) -> dict[str, Any]:
        return {"id": rid, "created_at": datetime.now(UTC).isoformat(timespec="seconds"), **row}

    def record_violation(self, row: dict[str, Any]) -> int:
        self._violations.append(self._stamp(row, len(self._violations) + 1))
        return len(self._violations)

    def record_injection(self, row: dict[str, Any]) -> int:
        self._injections.append(self._stamp(row, len(self._injections) + 1))
        return len(self._injections)

    def violations(self, incident_id: str | None = None) -> list[dict[str, Any]]:
        return [dict(r) for r in self._violations if incident_id in (None, r.get("incident_id"))]

    def injections(self, run_id: str | None = None, incident_id: str | None = None) -> list[dict[str, Any]]:
        return [
            dict(r)
            for r in self._injections
            if run_id in (None, r.get("run_id")) and incident_id in (None, r.get("incident_id"))
        ]

    def mark_scanned(self, run_id: str) -> None:
        self._scanned.add(run_id)

    def scanned(self, run_id: str) -> bool:
        return run_id in self._scanned
