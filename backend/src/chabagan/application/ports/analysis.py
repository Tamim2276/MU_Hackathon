"""Analysis ports — the services Ragib's code calls (BUILD_PLAN 4.6), plus the config source they read."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from chabagan.domain.shared.events import DomainEvent
from chabagan.domain.slo.config import SloConfigSet
from chabagan.domain.slo.detection import Detection
from chabagan.domain.slo.snapshot import IndicatorSnapshot


class IndicatorEvaluator(Protocol):
    def evaluate(
        self,
        run_id: str,
        service: str,
        at: datetime | None = None,
        kind: str = "availability",
        subject: str | None = None,
    ) -> IndicatorSnapshot: ...


class AnalysisService(Protocol):
    def correlate(self, incident_id: str) -> Any: ...  # EvidenceBundle (Y9)

    def attribute(self, incident_id: str) -> Any: ...  # Attribution (Y5)

    def assess_impact(self, incident_id: str) -> Any: ...  # Impact (Y6)


class SloConfigSource(Protocol):
    """The SLO config in force and its version id (config_versions, Y4). Version None = file, not stored."""

    def current(self) -> tuple[int | None, SloConfigSet]: ...


@dataclass(frozen=True)
class ConfigVersion:
    id: int
    kind: str  # "slo" | "safety" | "agent" | "platform"
    body: dict[str, Any]
    source: str  # "file" | "api"
    actor: str
    reason: str
    created_at: datetime


class ConfigVersionStore(Protocol):
    def add(
        self, kind: str, body: dict[str, Any], source: str, actor: str, reason: str, at: datetime
    ) -> int: ...

    def latest(self, kind: str) -> ConfigVersion | None: ...

    def get(self, version_id: int) -> ConfigVersion | None: ...

    def list(self, kind: str | None = None) -> list[ConfigVersion]: ...


class SnapshotStore(Protocol):
    """indicator_snapshots: every evaluation that was shown or acted on, as stored JSON bodies."""

    def add(self, snapshot: IndicatorSnapshot, body: dict[str, Any]) -> int: ...

    def get(self, snapshot_id: int) -> dict[str, Any] | None: ...

    def latest(
        self, run_id: str, service: str, kind: str = "availability", subject: str | None = None
    ) -> dict[str, Any] | None: ...

    def count(self, run_id: str | None = None) -> int: ...


@dataclass(frozen=True)
class DetectionRecord:
    id: int
    run_id: str
    service: str
    kind: str
    group_key: str
    subject: str | None
    as_of: datetime
    snapshot_id: int | None
    severity_hint: str
    summary: str
    incident_id: str | None


class DetectionStore(Protocol):
    def add(self, d: Detection, snapshot_id: int | None, incident_id: str | None) -> int: ...

    def by_group(self, group_key: str) -> DetectionRecord | None: ...

    def list(self, run_id: str | None = None) -> list[DetectionRecord]: ...


class DetectionSink(Protocol):
    """The part of Ragib's IncidentCommand the detector calls: opens or updates an incident; returns id."""

    def report_detection(self, d: Detection) -> str: ...


class EventPublisher(Protocol):
    """Where analysis-side domain events go (Ragib's event store once R2 lands)."""

    def publish(self, event: DomainEvent) -> None: ...


class AttributionStore(Protocol):
    """Full attributions (evidence, ruled-out, narrative); the incident keeps only the summary (R2)."""

    def add(self, incident_id: str, run_id: str, body: dict[str, Any]) -> str: ...  # returns "ATT-0001"

    def get(self, attribution_id: str) -> dict[str, Any] | None: ...

    def latest(self, incident_id: str) -> dict[str, Any] | None: ...

    def list(self, run_id: str | None = None) -> list[dict[str, Any]]: ...


class AttributionSink(Protocol):
    """The part of Ragib's IncidentCommand the attribution stage calls."""

    def propose_attribution(self, incident_id: str, a: Any, actor: str) -> str: ...

    def decline_attribution(self, incident_id: str, reason: str, missing: list[str], actor: str) -> None: ...
