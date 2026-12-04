"""Incident projection (table incidents) and per-prefix record ids (table id_counters)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from chabagan.adapters.persistence.sqlalchemy.models.incidents import IncidentRow
from chabagan.application.ports.events import EventStore
from chabagan.domain.lifecycle import Incident
from chabagan.domain.shared.ids import prefixed_id

# Projection columns filled from Incident.snapshot(); the others are owned by later stages.
_FROM_SNAPSHOT = (
    "id",
    "run_id",
    "service",
    "group_key",
    "summary",
    "status",
    "severity",
    "severity_reason",
    "version",
    "opened_at",
    "updated_at",
    "closed_at",
    "recovery_verified",
    "reopen_count",
    "escalation_reasons",
)


class IncidentProjection:
    def __init__(self, session: Session) -> None:
        self._s = session

    def update(self, incident: Incident) -> None:
        snap = incident.snapshot()
        row = self._s.get(IncidentRow, incident.id)
        if row is None:
            row = IncidentRow(id=incident.id)
            self._s.add(row)
        for name in _FROM_SNAPSHOT:
            value = snap[name]
            setattr(row, name, list(value) if isinstance(value, tuple) else value)
        self._s.flush()

    def get(self, incident_id: str) -> dict[str, Any] | None:
        row = self._s.get(IncidentRow, incident_id, populate_existing=True)
        if row is None:
            return None
        return {c.key: getattr(row, c.key) for c in IncidentRow.__table__.columns}

    def rebuild(self, incident_id: str, events: EventStore) -> None:
        self.update(Incident.from_history(events.load(incident_id)))


class SqlIdAllocator:
    """INC-0001, PLAN-0001, ... one counter per prefix, safe with several API instances."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def next(self, prefix: str) -> str:
        number = self._s.execute(
            text(
                "INSERT INTO id_counters (prefix, last) VALUES (:p, 1) "
                "ON CONFLICT (prefix) DO UPDATE SET last = id_counters.last + 1 RETURNING last"
            ),
            {"p": prefix},
        ).scalar_one()
        return prefixed_id(prefix, number)
