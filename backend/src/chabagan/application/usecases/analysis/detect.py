"""Indicator storage/recompute and the incident detector (Y4).

IndicatorService: evaluate + store a snapshot (with its config version);
recompute on stored data — no re-ingest.
Detector: each tick, evaluate as of the scenario clock and turn what it sees into Detections:
  burn (a tier fired), canary subset, pod health, no data.
`group_key` dedupe: two ticks never open two incidents.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from chabagan.application.ports.analysis import (
    DetectionSink,
    DetectionStore,
    IndicatorEvaluator,
    SloConfigSource,
    SnapshotStore,
)
from chabagan.application.ports.context import PlatformContext
from chabagan.application.ports.telemetry import MetricsQuery, RunRepository
from chabagan.domain.shared.errors import NotFound
from chabagan.domain.shared.serial import jsonable
from chabagan.domain.slo.detection import Detection, group_key
from chabagan.domain.slo.snapshot import IndicatorSnapshot

REQUEST_PATH_KINDS = ("part1", "corrected")
COUNTER_PATH_KINDS = ("advanced", "variant")
SubjectLister = Callable[[str, str], dict[str, list[str]]]


def snapshot_body(snap: IndicatorSnapshot) -> dict[str, Any]:
    body = jsonable(snap)
    body.pop("gaps", None)
    body["gaps"] = list(snap.gaps)
    return body


class IndicatorService:
    def __init__(
        self,
        evaluator: IndicatorEvaluator,
        snapshots: SnapshotStore,
        runs: RunRepository,
        config: SloConfigSource,
    ) -> None:
        self.evaluator = evaluator
        self.snapshots = snapshots
        self.runs = runs
        self.config = config

    def compute(
        self,
        run_id: str,
        service: str,
        at: datetime | None = None,
        kind: str = "availability",
        subject: str | None = None,
    ) -> tuple[IndicatorSnapshot, dict[str, Any]]:
        snap = self.evaluator.evaluate(run_id, service, at=at, kind=kind, subject=subject)
        body = snapshot_body(snap)
        sid = self.snapshots.add(snap, body)
        return snap.with_id(sid), self.snapshots.get(sid)

    def recompute(self, run_id: str, service: str | None = None) -> list[dict[str, Any]]:
        """Same stored rows, current config: nothing is ingested again (R1, ET-04)."""
        if self.runs.get(run_id) is None:
            raise NotFound("run", run_id)
        _, cfg = self.config.current()
        services = [service] if service else sorted(cfg.services)
        for s in services:
            if s not in cfg.services:
                raise NotFound("service", s)
        return [self.compute(run_id, s)[1] for s in services]


class Detector:
    def __init__(
        self,
        indicators: IndicatorService,
        detections: DetectionStore,
        sink: DetectionSink,
        runs: RunRepository,
        metrics: MetricsQuery,
        context: PlatformContext,
        config: SloConfigSource,
        subjects: SubjectLister | None = None,
    ) -> None:
        self.subjects = subjects  # advanced runs: latency routes, merchants, routes per service
        self.indicators = indicators
        self.detections = detections
        self.sink = sink
        self.runs = runs
        self.metrics = metrics
        self.context = context
        self.config = config
        self._last_as_of: dict[str, datetime] = {}

    def tick(self, run_id: str) -> list[Detection]:
        """Evaluate once per clock position; report new detections. Returns the detections seen this tick."""
        run = self.runs.get(run_id)
        known = REQUEST_PATH_KINDS + (COUNTER_PATH_KINDS if self.subjects else ())
        if run is None or run.kind not in known or run.status in ("stopped", "failed"):
            return []
        if self._last_as_of.get(run_id) == run.clock_at:
            return []
        self._last_as_of[run_id] = run.clock_at
        _, cfg = self.config.current()
        seen: list[Detection] = []
        for service in sorted(cfg.services):
            snap, _ = self.indicators.compute(run_id, service, at=run.clock_at)
            found = self._detections(run, service, snap)
            if run.kind in COUNTER_PATH_KINDS:
                found += self._counter_detections(run, service, snap)
            for d in found:
                seen.append(d)
                if self.detections.by_group(d.group_key) is not None:
                    continue  # already reported: one incident per group key
                incident_id = self.sink.report_detection(d)
                self.detections.add(d, snap.id, incident_id)
        return seen

    def _detections(self, run: Any, service: str, snap: IndicatorSnapshot) -> list[Detection]:
        out: list[Detection] = []
        rid = run.id
        if snap.decision.get("stopped"):
            return out  # both telemetry paths down: analysis stopped, the reason is on the snapshot (14C-1)
        if snap.no_data:
            if run.clock_at > run.window_start:
                out.append(
                    Detection(
                        rid,
                        service,
                        "no_data",
                        group_key(rid, service, "no_data"),
                        None,
                        snap,
                        "SEV-3",
                        f"{service}: no data in the window — never treated as zero errors",
                    )
                )
            return out
        decision = snap.decision
        if decision.get("fired_tiers"):
            removed = {e.rule_id: e.removed for e in snap.exclusions}
            seen = snap.totals.get("seen") or 0
            extras = []
            shed = next(
                (
                    removed[r.id]
                    for r in self._rules(service)
                    if r.match.get("mesh_rejected") is True and r.id in removed
                ),
                0,
            )
            if shed and seen:
                extras.append(f"shed rate {100 * shed / seen:.0f}% removed as rate-limited")
            burn = (snap.single_window_burn or {}).get("burn")
            burn_text = f"burn {burn:.3g}x" if isinstance(burn, (int, float)) else "burn n/a"
            summary = (
                f"{service} user-visible errors {100 * (snap.error_rate or 0):.1f}% "
                f"({burn_text}); {decision.get('reason')}" + (f"; {'; '.join(extras)}" if extras else "")
            )
            out.append(
                Detection(
                    rid,
                    service,
                    "burn",
                    group_key(rid, service, "burn"),
                    None,
                    snap,
                    decision.get("severity_hint") or "SEV-2",
                    summary,
                )
            )
        for sub in decision.get("subsets", []):
            if decision.get("page"):
                break  # the edge page already covers it
            out.append(
                Detection(
                    rid,
                    service,
                    sub["kind"],
                    group_key(rid, service, sub["kind"], sub["rule_id"]),
                    sub["rule_id"],
                    snap,
                    "SEV-2",
                    f"{service}: {sub['kind']} subset failing ({sub['errors']}/{sub['rows']}); edge SLI "
                    f"within objective — no page",
                )
            )
        out += self._pod_health(run, service, snap)
        return out

    def _counter_detections(self, run: Any, service: str, availability: IndicatorSnapshot) -> list[Detection]:
        """72 h counters (R8): scrape gaps, latency, per-merchant and per-route SLIs, each its own detection.

        A tier held by the low-traffic guard is recorded on its snapshot ("low traffic — review"), not opened.
        """
        rid = run.id
        out: list[Detection] = []
        gaps = [g for g in availability.gaps if g.startswith("scrape gap")]
        if gaps and not availability.no_data:
            out.append(
                Detection(
                    rid,
                    service,
                    "no_data",
                    group_key(rid, service, "no_data", "scrape-gap"),
                    "scrape-gap",
                    availability,
                    "SEV-3",
                    f"{service}: {'; '.join(gaps)}",
                )
            )
        lister = self.subjects or (lambda _r, _s: {})
        for kind, subjects in lister(rid, service).items():
            for subject in subjects:
                snap, _ = self.indicators.compute(rid, service, at=run.clock_at, kind=kind, subject=subject)
                d = snap.decision
                if not d.get("fired_tiers"):
                    continue
                out.append(
                    Detection(
                        rid,
                        service,
                        kind,
                        group_key(rid, service, kind, subject),
                        subject,
                        snap,
                        d.get("severity_hint") or "SEV-2",
                        f"{d.get('reason')}; firing since {d.get('firing_since')}"
                        + ("; aggregate availability within objective" if not availability.pages else ""),
                    )
                )
        return out

    def _rules(self, service: str) -> list[Any]:
        _, cfg = self.config.current()
        return cfg.for_service(service).exclusions

    def _pod_health(self, run: Any, service: str, snap: IndicatorSnapshot) -> list[Detection]:
        pods = set(self.context.mesh(run.id).pods.get(service, []))
        if not pods:
            return []
        done = [m for m in self.metrics.window_metrics(run.id).items if m.window_end <= run.clock_at]
        bad: dict[str, list[str]] = {}
        for m in done:
            pod = m.labels.get("pod")
            if pod not in pods:
                continue
            if m.name == "kube_pod_status_ready" and m.value < 1:
                bad.setdefault(pod, []).append(f"{m.ref} ready={m.value:g}")
            elif m.name == "kube_pod_container_status_restarts_total" and m.value > 0:
                bad.setdefault(pod, []).append(f"{m.ref} restarts={m.value:g}")
        return [
            Detection(
                run.id,
                service,
                "pod_health",
                group_key(run.id, service, "pod_health", pod),
                pod,
                snap,
                "SEV-2",
                f"{service}: pod {pod} unhealthy ({', '.join(sorted(why))}); one replica of "
                f"{len(pods)} — edge SLI {100 * (snap.sli or 0):.2f}%",
            )
            for pod, why in sorted(bad.items())
        ]
