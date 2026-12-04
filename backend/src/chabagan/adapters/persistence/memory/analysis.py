"""In-memory analysis stores: config versions, snapshots, detections, and a stand-in incident sink."""

from __future__ import annotations

import copy
import threading
from datetime import datetime
from typing import Any

from chabagan.application.ports.analysis import ConfigVersion, DetectionRecord
from chabagan.domain.shared.ids import prefixed_id
from chabagan.domain.slo.detection import Detection
from chabagan.domain.slo.snapshot import IndicatorSnapshot


class InMemoryConfigVersions:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._rows: list[ConfigVersion] = []

    def add(self, kind: str, body: dict[str, Any], source: str, actor: str, reason: str, at: datetime) -> int:
        with self._lock:
            vid = len(self._rows) + 1
            self._rows.append(ConfigVersion(vid, kind, copy.deepcopy(body), source, actor, reason, at))
            return vid

    def latest(self, kind: str) -> ConfigVersion | None:
        rows = [r for r in self._rows if r.kind == kind]
        return rows[-1] if rows else None

    def get(self, version_id: int) -> ConfigVersion | None:
        return self._rows[version_id - 1] if 0 < version_id <= len(self._rows) else None

    def list(self, kind: str | None = None) -> list[ConfigVersion]:
        return [r for r in self._rows if kind is None or r.kind == kind]


class InMemorySnapshots:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._rows: list[tuple[IndicatorSnapshot, dict[str, Any]]] = []

    def add(self, snapshot: IndicatorSnapshot, body: dict[str, Any]) -> int:
        with self._lock:
            sid = len(self._rows) + 1
            self._rows.append((snapshot, {**body, "id": sid}))
            return sid

    def get(self, snapshot_id: int) -> dict[str, Any] | None:
        return self._rows[snapshot_id - 1][1] if 0 < snapshot_id <= len(self._rows) else None

    def latest(
        self, run_id: str, service: str, kind: str = "availability", subject: str | None = None
    ) -> dict[str, Any] | None:
        hits = [
            (s.as_of, i, b)
            for i, (s, b) in enumerate(self._rows)
            if s.run_id == run_id and s.service == service and s.kind == kind and s.subject == subject
        ]
        return max(hits)[2] if hits else None

    def count(self, run_id: str | None = None) -> int:
        return sum(1 for s, _ in self._rows if run_id is None or s.run_id == run_id)


class InMemoryDetections:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._rows: list[DetectionRecord] = []

    def add(self, d: Detection, snapshot_id: int | None, incident_id: str | None) -> int:
        with self._lock:
            did = len(self._rows) + 1
            self._rows.append(
                DetectionRecord(
                    did,
                    d.run_id,
                    d.service,
                    d.kind,
                    d.group_key,
                    d.subject,
                    d.snapshot.as_of,
                    snapshot_id,
                    d.severity_hint,
                    d.summary,
                    incident_id,
                )
            )
            return did

    def by_group(self, group_key: str) -> DetectionRecord | None:
        for r in self._rows:
            if r.group_key == group_key:
                return r
        return None

    def list(self, run_id: str | None = None) -> list[DetectionRecord]:
        return [r for r in self._rows if run_id is None or r.run_id == run_id]


class LocalIncidentSink:
    """Stand-in for Ragib's IncidentCommand.report_detection until R2: one INC id per group key."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.opened: dict[str, str] = {}
        self.reports: list[Detection] = []
        self.attributions: list[tuple[str, Any, str]] = []
        self.declined: list[tuple[str, str, list[str], str]] = []
        self.impacts: list[tuple[str, Any, Any, str]] = []

    def report_detection(self, d: Detection) -> str:
        with self._lock:
            self.reports.append(d)
            if d.group_key not in self.opened:
                self.opened[d.group_key] = prefixed_id("INC", len(self.opened) + 1)
            return self.opened[d.group_key]

    def propose_attribution(self, incident_id: str, a: Any, actor: str) -> str:
        with self._lock:
            self.attributions.append((incident_id, a, actor))
            return str(getattr(a, "id", None) or incident_id)

    def decline_attribution(self, incident_id: str, reason: str, missing: list[str], actor: str) -> None:
        with self._lock:
            self.declined.append((incident_id, reason, list(missing), actor))

    def record_impact(self, incident_id: str, impact: Any, severity: Any, actor: str) -> None:
        with self._lock:
            self.impacts.append((incident_id, impact, severity, actor))


class RecordingPublisher:
    """EventPublisher stand-in: keeps analysis-side events in memory until the event store is wired."""

    def __init__(self) -> None:
        self.events: list[Any] = []

    def publish(self, event: Any) -> None:
        self.events.append(event)


class InMemoryAttributions:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._rows: list[tuple[str, str, str, dict[str, Any]]] = []  # (id, incident, run, body)

    def add(self, incident_id: str, run_id: str, body: dict[str, Any]) -> str:
        with self._lock:
            aid = f"ATT-{len(self._rows) + 1:04d}"
            self._rows.append((aid, incident_id, run_id, {**body, "id": aid}))
            return aid

    def get(self, attribution_id: str) -> dict[str, Any] | None:
        return next((b for a, _, _, b in self._rows if a == attribution_id), None)

    def latest(self, incident_id: str) -> dict[str, Any] | None:
        rows = [b for _, i, _, b in self._rows if i == incident_id]
        return rows[-1] if rows else None

    def list(self, run_id: str | None = None) -> list[dict[str, Any]]:
        return [b for _, _, r, b in self._rows if run_id is None or r == run_id]


class InMemoryImpacts:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._rows: list[tuple[str, str, dict[str, Any]]] = []  # (incident, run, body)

    def add(self, incident_id: str, run_id: str, body: dict[str, Any]) -> int:
        with self._lock:
            iid = len(self._rows) + 1
            self._rows.append((incident_id, run_id, {**body, "id": iid}))
            return iid

    def latest(self, incident_id: str) -> dict[str, Any] | None:
        rows = [b for i, _, b in self._rows if i == incident_id]
        return rows[-1] if rows else None

    def list(self, run_id: str | None = None) -> list[dict[str, Any]]:
        return [b for _, r, b in self._rows if run_id is None or r == run_id]
