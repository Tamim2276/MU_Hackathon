"""Detection (BUILD_PLAN 4.6 `Detection`): why the detector wants an incident opened — or recorded why not.

Defined here (analysis domain) so the detector has no dependency on the incidents package;
Ragib's IncidentCommand
port takes this same type (`from chabagan.domain.slo.detection import Detection`).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from chabagan.domain.slo.snapshot import IndicatorSnapshot

DETECTION_KINDS = (
    "burn",
    "canary",
    "pod_health",
    "latency",
    "merchant",
    "route",
    "no_data",
    "config_anomaly",
)


@dataclass(frozen=True)
class Detection:
    run_id: str
    service: str
    kind: str  # one of DETECTION_KINDS
    group_key: str
    subject: str | None
    snapshot: IndicatorSnapshot
    severity_hint: str
    summary: str
    related_alerts: list[str] = field(default_factory=list)


def group_key(run_id: str, service: str, kind: str, subject: str | None = None) -> str:
    """Stable dedupe key: two ticks with the same key never open two incidents."""
    return ":".join([run_id, service, kind, subject or "-"])
