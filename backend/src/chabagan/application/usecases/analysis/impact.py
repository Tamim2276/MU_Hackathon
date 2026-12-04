"""Impact assessment (Y6): blast radius, user-visible vs internal, amplification, severity -> the incident.

Reads the incident's detections, the stored indicator snapshot and the latest attribution, measures impact
from request rows and Envoy counters through the ports, decides severity by policy and records it with
`record_impact`. Severity comes from measured impact only; how many reports there were never counts.
"""

from __future__ import annotations

from typing import Any

from chabagan.application.ports.analysis import (
    AttributionStore,
    DetectionStore,
    SloConfigSource,
    SnapshotStore,
)
from chabagan.application.ports.context import PlatformContext
from chabagan.application.ports.telemetry import MetricsQuery, RunRepository
from chabagan.domain.impact.impact import RQ_TOTAL, assess, blast_radius, pods_of
from chabagan.domain.impact.severity import Subset, decide_severity
from chabagan.domain.shared.errors import NotFound
from chabagan.domain.shared.serial import jsonable

ACTOR = "impact-assessor"


class AssessImpact:
    def __init__(
        self,
        metrics: MetricsQuery,
        runs: RunRepository,
        context: PlatformContext,
        snapshots: SnapshotStore,
        detections: DetectionStore,
        attributions: AttributionStore,
        incidents: Any,  # IncidentCommand.record_impact (Ragib) or the local sink
        impacts: Any,  # ImpactStore: add(incident_id, run_id, body) / latest(incident_id)
        config: SloConfigSource,
    ) -> None:
        self.metrics, self.runs, self.context = metrics, runs, context
        self.snapshots, self.detections, self.attributions = snapshots, detections, attributions
        self.incidents, self.impacts, self.config = incidents, impacts, config

    def run(self, incident_id: str, actor: str = ACTOR) -> dict[str, Any]:
        body = self.analyse(incident_id)
        self.impacts.add(incident_id, body["run_id"], body)
        record = getattr(self.incidents, "record_impact", None)
        if record is not None:
            record(incident_id, body["impact"], body["severity"], actor)
        return body

    def analyse(self, incident_id: str) -> dict[str, Any]:
        recs = [r for r in self.detections.list() if r.incident_id == incident_id]
        if not recs:
            raise NotFound("detection for incident", incident_id)
        primary = recs[0]
        run = self.runs.get(primary.run_id)
        if run is None:
            raise NotFound("run", primary.run_id)
        at = run.clock_at or run.window_end
        snap = (self.snapshots.get(primary.snapshot_id) if primary.snapshot_id else None) or (
            self.snapshots.latest(run.id, primary.service) or {}
        )
        attribution = self.attributions.latest(incident_id)
        edge = self.context.edge_path(run.id)
        rows = [r for r in self.metrics.requests(run.id, run.window_start, at).items]
        metrics = [m for m in self.metrics.window_metrics(run.id).items if m.window_end <= at]

        _, cfg = self.config.current()
        rules = cfg.for_service(primary.service).exclusions if primary.service in cfg.services else []
        pods = pods_of(attribution) + [r.subject for r in recs if r.kind == "pod_health" and r.subject]
        radius = blast_radius(rows, edge_services=edge, pods=pods)
        impact = assess(
            rows,
            metrics,
            service=primary.service,
            radius=radius,
            upstream=_upstream(attribution, metrics),
            exclusions=rules,
        )
        subsets = [
            Subset(s["kind"], s["rule_id"], f"{s['errors']}/{s['rows']} failing")
            for s in (snap.get("decision") or {}).get("subsets", [])
        ] + [Subset("pod", p, "one replica") for p in radius.pods]
        anomaly = next((r.summary for r in recs if r.kind not in ("burn", "no_data")), None)
        severity = decide_severity(
            edge_service=primary.service in edge,
            tiers=snap.get("tiers") or [],
            subsets=subsets,
            subset_kinds=cfg.severity_subset_kinds,
            anomaly=anomaly,
            user_visible_errors=impact.user_visible_errors,
            attribution_support=_support(attribution),
        )
        return {
            "incident_id": incident_id,
            "run_id": run.id,
            "service": primary.service,
            "as_of": jsonable(at),
            "snapshot_id": snap.get("id"),
            "attribution_id": (attribution or {}).get("id"),
            "related_detections": [r.group_key for r in recs[1:]],
            "impact": jsonable(impact),
            "severity": jsonable(severity),
        }

    def latest(self, incident_id: str) -> dict[str, Any]:
        body = self.impacts.latest(incident_id)
        if body is None:
            raise NotFound("impact for incident", incident_id)
        return body


def _support(attribution: dict[str, Any] | None) -> str | None:
    if not attribution:
        return None
    if attribution.get("decision") == "UNATTRIBUTED":
        return "insufficient"
    return attribution.get("support")


def _upstream(attribution: dict[str, Any] | None, metrics: list[Any]) -> str | None:
    """Count only the attributed upstream's cluster when the counters name it; else all clusters."""
    name = (attribution or {}).get("object_name")
    clusters = {m.labels.get("cluster") or "" for m in metrics if m.name == RQ_TOTAL}
    return name if name and any(name in c for c in clusters) else None
