"""Evidence linker (BUILD_PLAN 4.9 step 9, Y5 S4): every claim cites >= 1 metric, log line and trace span.

Each `EvidenceItem` carries the query that finds it, so an operator can re-run it. When a kind of evidence
does not exist, nothing is invented: the gap goes into `missing` (a `gap` item names what was looked for).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from chabagan.domain.attribution.failure_modes import FailureSignature, from_log, from_span
from chabagan.domain.attribution.mechanisms import CATALOGUE
from chabagan.domain.attribution.ranking import AttributionDecision, Claim
from chabagan.domain.telemetry.models import ChangeEvent, LogLine, MetricSample, Span
from chabagan.domain.telemetry.objects import service_from_cluster

ROLES = ("supports", "rules_out", "gap")
EVIDENCE_KINDS = ("metric", "log", "span", "change", "query")
EDGE_ERRORS = "http_requests_errors_total"
EDGE_SOURCE = "gateway-edge"

# What a signal means when it moves (general Envoy / Kubernetes knowledge, used for labels only).
SIGNAL_MEANING = {
    "envoy_cluster_upstream_cx_overflow": "connection limit reached: requests queue (the early signal)",
    "envoy_cluster_upstream_rq_pending_overflow": "pending queue full: each overflow is a fast-fail 503",
    "envoy_cluster_upstream_rq_active_overflow": "HTTP/2 active-request limit reached",
    "envoy_cluster_outlier_detection_ejections_active": "upstream hosts ejected",
    "envoy_cluster_upstream_rq_retry": "retried attempts",
    "envoy_http_local_rate_limited": "requests shed by the local rate limiter",
    "kube_pod_status_ready": "pod readiness",
    "kube_pod_container_status_restarts_total": "container restarts",
}
READY = "kube_deployment_status_replicas_ready"
POD_SIGNALS = ("kube_pod_status_ready", "kube_pod_container_status_restarts_total")


@dataclass(frozen=True)
class EvidenceItem:
    """BUILD_PLAN 4.5 `EvidenceItem`."""

    kind: str  # EVIDENCE_KINDS
    ref: str | None  # MET-/LOG-/SPN-/CFG-/EVT- id; None for a gap
    label: str
    query: str
    role: str  # ROLES
    value: float | None = None
    about: str | None = None  # the claim / alternative it is attached to


@dataclass(frozen=True)
class EvidenceBundle:
    items: list[EvidenceItem]
    missing: list[str]

    def of(self, kind: str, role: str = "supports") -> list[EvidenceItem]:
        return [i for i in self.items if i.kind == kind and i.role == role]

    @property
    def minimum_met(self) -> bool:
        return all(self.of(k) for k in ("metric", "log", "span"))


def _sel(labels: dict[str, str]) -> str:
    return ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))


def _window(start: datetime | None, end: datetime | None) -> str:
    if start is None or end is None:
        return ""
    return f" [{start.isoformat()} .. {end.isoformat()}]"


def metric_query(sample: MetricSample) -> str:
    return f"sum(increase({sample.name}{{{_sel(sample.labels)}}}))" + _window(
        sample.window_start, sample.window_end
    )


def log_query(line: LogLine) -> str:
    key = f'trace_id="{line.trace_id}"' if line.trace_id else f'request_id="{line.request_id}"'
    if not line.trace_id and not line.request_id:
        key = f'ref="{line.ref}"'
    return f'logs{{service="{line.service}"}} | {key}'


def span_query(span: Span) -> str:
    return f'spans{{trace_id="{span.trace_id}",span_id="{span.span_id}"}}'


def change_query(change: ChangeEvent) -> str:
    return f'changes{{source="{change.source}",object="{change.target}",field="{change.field}"}}'


def _about(sample: MetricSample, services: set[str], pods: set[str]) -> bool:
    """Does this sample describe one of the affected services / pods? Unlabelled samples count."""
    labels = sample.labels
    cluster = service_from_cluster(labels.get("cluster"))
    names = {cluster, labels.get("service"), labels.get("deployment"), labels.get("pod")} - {None}
    if not names:
        return True
    return bool(names & (services | pods)) or labels.get("workload") in services


def _metric_items(
    names: Iterable[str],
    metrics: Sequence[MetricSample],
    services: set[str],
    pods: set[str],
    about: str,
    edge_errors: float | None,
) -> list[EvidenceItem]:
    out = []
    for name in names:
        samples = [m for m in metrics if m.name == name and _about(m, services, pods)]
        if not samples:
            out.append(
                EvidenceItem(
                    "metric",
                    None,
                    f"{name}: no samples in the telemetry ({SIGNAL_MEANING.get(name, 'expected signal')})",
                    f"{name}{{}}",
                    "gap",
                    about=about,
                )
            )
            continue
        for m in samples:
            meaning = SIGNAL_MEANING.get(name, "expected signal")
            label = f"{name} = {m.value:g}: {meaning}"
            counts_503s = name == "envoy_cluster_upstream_rq_pending_overflow" and m.value and edge_errors
            if counts_503s and abs(m.value - edge_errors) <= 0.01 * edge_errors:
                label += f"; equals the {edge_errors:g} user-visible errors"
            bad = m.value < 1 if name == "kube_pod_status_ready" else m.value > 0
            out.append(
                EvidenceItem(
                    "metric",
                    m.ref,
                    label,
                    metric_query(m),
                    "supports" if bad else "rules_out",
                    m.value,
                    about,
                )
            )
    return out


def _edge(metrics: Sequence[MetricSample], service: str | None, subset: str | None) -> list[MetricSample]:
    out = []
    for m in metrics:
        if m.name != EDGE_ERRORS or m.labels.get("source") != EDGE_SOURCE:
            continue
        if service and m.labels.get("service") not in (None, service):
            continue
        if subset is not None and m.labels.get("rollout") != subset:
            continue
        if subset is None and "rollout" in m.labels:
            continue
        out.append(m)
    return out


def _change_item(c: ChangeEvent, role: str, about: str, note: str = "") -> EvidenceItem:
    when = c.at.isoformat()
    who = f", by {c.author.id} ({c.author.kind})" if c.author else ""
    sha = f", commit {c.sha}" if c.sha else ""
    label = f"{c.target} {c.field}: {c.previous} -> {c.current}{sha}{who}, effective {when}"
    return EvidenceItem(
        "change", c.ref, label + (f" — {note}" if note else ""), change_query(c), role, about=about
    )


def link_evidence(
    decision: AttributionDecision,
    signature: FailureSignature,
    *,
    metrics: Sequence[MetricSample],
    logs: Sequence[LogLine],
    spans: Sequence[Span],
    changes: Sequence[ChangeEvent],
    edge_service: str | None = None,
) -> EvidenceBundle:
    """Attach the evidence behind the decision; whatever is missing is listed, never filled in."""
    claim: Claim | None = decision.claim
    subject = claim.object if claim else (decision.subject or "no cause")
    affected = set(signature.upstreams) | set(signature.failing_services)
    pods = set(signature.pods)
    if decision.cause_kind == "pod" and decision.subject:
        pods.add(decision.subject)
    items: list[EvidenceItem] = []

    # 1. user impact at the edge (what users saw), split by subset when the failure sits in one
    subset = signature.subsets[0] if signature.subsets else None
    edge = _edge(metrics, edge_service, subset) or _edge(metrics, edge_service, None)
    edge_total = sum(m.value for m in _edge(metrics, edge_service, None)) or None
    for m in edge:
        where = "".join(f" {k}={m.labels[k]}" for k in ("rollout", "status") if k in m.labels)
        where = f" on{where}" if where else ""
        items.append(
            EvidenceItem(
                "metric",
                m.ref,
                f"{m.name}{where} = {m.value:g}: user-visible errors at the edge",
                metric_query(m),
                "supports" if m.value > 0 else "rules_out",
                m.value,
                subject,
            )
        )

    # 2. mechanism signals for the claim (or the tied / correlated alternatives), pod signals for a pod cause
    for c in ([claim] if claim else []) + decision.alternatives:
        own = [s for s in c.signals if s != EDGE_ERRORS]  # subset errors are the edge item above
        affected = affected | {c.object.split("/", 1)[-1]}  # the claimed object's own service counts too
        items += _metric_items(own, metrics, affected, pods, c.object, edge_total)
        related = {
            s
            for mech in CATALOGUE
            if mech.object_kinds == ("DestinationRule",) and mech.id not in c.mechanisms
            for s in mech.signals
            if s not in c.signals
        }
        for item in _metric_items(sorted(related), metrics, affected, pods, c.object, edge_total):
            if item.role == "supports":
                items.append(
                    EvidenceItem(
                        item.kind,
                        item.ref,
                        "related: " + item.label,
                        item.query,
                        item.role,
                        item.value,
                        item.about,
                    )
                )
    for m in metrics:  # an affected upstream with no ready replica at all is down, whatever the cause
        if m.name == READY and m.labels.get("deployment") in affected and m.value == 0:
            label = f"{READY}{{deployment={m.labels['deployment']}}} = 0: no ready replica"
            items.append(EvidenceItem("metric", m.ref, label, metric_query(m), "supports", 0.0, subject))
    if decision.cause_kind == "pod":
        items += [
            i for i in _metric_items(POD_SIGNALS, metrics, affected, pods, subject, None) if i.role != "gap"
        ]

    # 3. the calls themselves: spans and logs the failure signature rests on
    chosen = set(signature.supporting)
    by_pod = pods if decision.cause_kind == "pod" else set()
    for s in spans:
        o = from_span(s)
        if s.ref in chosen or (by_pod and o.pod in by_pod and o.failed):
            flag = f" {o.flag}" if o.flag else ""
            hop = f"{s.service} -> {o.upstream}" if o.upstream else f"{s.service} (server side)"
            items.append(
                EvidenceItem(
                    "span",
                    s.ref,
                    f"{hop}: {o.http_status}{flag} ({s.kind})",
                    span_query(s),
                    "supports",
                    about=subject,
                )
            )
        elif o.reporter == "destination" and o.service in affected and not o.failed and o.http_status:
            items.append(
                EvidenceItem(
                    "span",
                    s.ref,
                    f"{s.service} served {o.http_status}: the upstream itself was healthy",
                    span_query(s),
                    "rules_out",
                    about="genuine upstream error",
                )
            )
    trace_ids = {s.trace_id for s in spans if s.ref in chosen}
    for line in logs:
        o = from_log(line)
        relevant = (
            line.ref in chosen
            or (line.trace_id and line.trace_id in trace_ids)
            or (o.upstream in affected and (o.failed or o.mesh_flag))
            or (by_pod and o.pod in by_pod)
            or (line.service in affected and (line.level or "").lower() in ("error", "fatal"))
        )
        if relevant:
            flag = f" [{line.response_flags}]" if line.response_flags and line.response_flags != "-" else ""
            msg = line.attributes.get("msg") or line.attributes.get("reason") or line.message[:120]
            items.append(
                EvidenceItem(
                    "log",
                    line.ref,
                    f"{line.service}{flag}: {msg}",
                    log_query(line),
                    "supports",
                    about=subject,
                )
            )

    # 4. the change(s) claimed, and the ones ruled out
    by_ref = {c.ref: c for c in changes}
    claimed = set(claim.change_refs if claim else [])
    for alt in decision.alternatives:
        for ref in alt.change_refs:
            if ref in by_ref:
                items.append(_change_item(by_ref[ref], "supports", alt.object, "correlated only"))
    for ref in sorted(claimed):
        if ref in by_ref:
            items.append(_change_item(by_ref[ref], "supports", subject))
    for r in decision.ruled_out:
        for ref in r.evidence_refs:
            if ref in by_ref and ref not in claimed:
                items.append(_change_item(by_ref[ref], "rules_out", r.candidate, r.reason))

    bundle = EvidenceBundle(items, [])
    missing = list(decision.missing)
    if decision.cause_kind != "none":
        for kind, label in (("metric", "metric"), ("log", "log line"), ("span", "trace span")):
            if not bundle.of(kind):
                note = f"no supporting {label} for {subject}"
                if note not in missing:
                    missing.append(note)
    return EvidenceBundle(items, missing)
