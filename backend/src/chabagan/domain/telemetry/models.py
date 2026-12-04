"""Telemetry vocabulary (BUILD_PLAN 4.5). Plain frozen dataclasses; field names are the contract."""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as dc_field
from datetime import datetime
from typing import Any

from chabagan.domain.shared.ids import request_id

PRINCIPAL_KINDS = ("human", "bot", "service_account", "unknown")
CHANGE_SOURCES = ("git", "gitops", "k8s_audit", "feature_flag")


def labels_key(labels: dict[str, str]) -> str:
    """Stable text key for a label set: same labels in any order give the same key."""
    return ",".join(f"{k}={labels[k]}" for k in sorted(labels))


@dataclass(frozen=True)
class RequestObservation:
    run_id: str
    seq: int
    ts: datetime
    route: str
    service: str
    outcome: str  # "success" | "error"
    attempt_number: int
    is_canary: bool
    mesh_rejected: bool
    latency_ms: int | None = None
    origin: str = "fixture"  # "fixture" | "tail"

    @property
    def id(self) -> str:
        return request_id(self.seq)

    @property
    def failed(self) -> bool:
        return self.outcome == "error"


@dataclass(frozen=True)
class MetricSample:
    run_id: str
    ref: str
    name: str
    labels: dict[str, str]
    window_start: datetime
    window_end: datetime
    value: float
    origin: str = "fixture"

    @property
    def labels_key(self) -> str:
        return labels_key(self.labels)


@dataclass(frozen=True)
class CounterSeries:
    run_id: str
    name: str
    labels: dict[str, str]
    kind: str  # "counter" | "gauge"
    start: datetime
    step_seconds: int
    values: list[float | None]

    @property
    def labels_key(self) -> str:
        return labels_key(self.labels)

    @property
    def missing_points(self) -> int:
        return sum(1 for v in self.values if v is None)


@dataclass(frozen=True)
class LogLine:
    run_id: str
    ref: str
    ts: datetime
    service: str | None
    level: str | None
    message: str
    trace_id: str | None = None
    request_id: str | None = None
    response_flags: str | None = None
    reporter: str | None = None
    upstream_cluster: str | None = None
    attributes: dict[str, Any] = dc_field(default_factory=dict)


@dataclass(frozen=True)
class Span:
    run_id: str
    ref: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    service: str | None
    kind: str  # "SERVER" | "CLIENT" | other OTLP kinds upper-cased
    status: str  # "OK" | "ERROR" | "UNSET"
    start: datetime | None
    end: datetime | None
    attributes: dict[str, Any] = dc_field(default_factory=dict)


@dataclass(frozen=True)
class Principal:
    id: str
    kind: str  # one of PRINCIPAL_KINDS


@dataclass(frozen=True)
class ChangeEvent:
    run_id: str
    ref: str
    source: str  # one of CHANGE_SOURCES
    at: datetime  # effective time: synced -> merged -> committed -> at (recorded separately below)
    repo: str | None = None
    path: str | None = None
    object_kind: str | None = None
    object_name: str | None = None
    field: str | None = None
    previous: str | None = None
    current: str | None = None
    sha: str | None = None
    author: Principal | None = None
    merged_by: Principal | None = None
    signed: bool | None = None
    squash: bool | None = None
    message: str | None = None
    is_emergency: bool | None = None
    change_record: str | None = None
    committed_at: datetime | None = None
    merged_at: datetime | None = None
    synced_at: datetime | None = None
    raw: dict[str, Any] = dc_field(default_factory=dict)

    @property
    def target(self) -> str | None:
        """`Kind/name` of the changed object, or None when the source names no object."""
        if self.object_kind and self.object_name:
            return f"{self.object_kind}/{self.object_name}"
        return None


@dataclass(frozen=True)
class ServiceInfo:
    id: str
    owner: str | None
    edge_path: bool


@dataclass(frozen=True)
class SyncWindow:
    kind: str  # "allow" | "deny"
    schedule: str
    duration: str
    applications: list[str]
    manual_sync: bool
    timezone: str | None = None
    active_at_end: bool | None = None


@dataclass(frozen=True)
class ControllerInfo:
    name: str
    kind: str  # "argocd" | "flux"
    app: str | None
    path: str | None
    auto_sync: bool
    self_heal: bool
    revert_within_seconds: int | None = None
    interval_seconds: int | None = None
    backoff_seconds: list[int] = dc_field(default_factory=list)
    sync_windows: list[SyncWindow] = dc_field(default_factory=list)


@dataclass(frozen=True)
class MeshInfo:
    mode: str  # "sidecar" | "ambient"
    protocol: str | None
    waypoints: list[dict[str, Any]] = dc_field(default_factory=list)
    stats_matcher: list[str] = dc_field(default_factory=list)
    pods: dict[str, list[str]] = dc_field(default_factory=dict)
    canary_routes: list[dict[str, Any]] = dc_field(default_factory=list)
    retry_policy: dict[str, Any] | None = None
