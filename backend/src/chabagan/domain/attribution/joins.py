"""Correlate (R9, Y9 S1): join logs to traces by trace_id / request id; orphan CLIENT spans; gaps.

    joined        a log line whose trace_id (or request id) finds spans
    gap           a log trace_id with no span (sampled out or dropped), a CLIENT span whose parent
                  link is missing inside a trace that has a root (broken traceparent): reported,
                  never read as "no problem"
    orphan        a CLIENT span to an upstream that does emit SERVER spans elsewhere, with no SERVER
                  child: the call never reached the server (caller-side rejection, e.g. UO) — evidence
    uninstrumented an upstream that only ever appears as CLIENT spans: no server spans exist, so a missing
                  child there says nothing

Every item carries the query that finds it, so an operator can re-run it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from chabagan.domain.attribution.evidence import EvidenceBundle, EvidenceItem, log_query, span_query
from chabagan.domain.attribution.failure_modes import from_span
from chabagan.domain.telemetry.models import LogLine, Span

REQUEST_ID_KEYS = ("x-request-id", "http.request.header.x-request-id", "request_id", "guid:x-request-id")


@dataclass(frozen=True)
class JoinGap:
    ref: str
    note: str
    query: str


@dataclass(frozen=True)
class Orphan:
    span: Span
    upstream: str | None
    note: str


@dataclass(frozen=True)
class Correlation:
    joined: list[tuple[str, str, str]]  # (log ref, span ref, joined by)
    orphans: list[Orphan]
    uninstrumented: list[str]
    gaps: list[JoinGap]

    def summary(self) -> str:
        return (
            f"{len(self.joined)} log-span joins, {len(self.orphans)} orphan CLIENT span(s), "
            f"{len(self.gaps)} failed join(s)"
        )


def trace_query(trace_id: str) -> str:
    return f'{{ trace:id = "{trace_id}" }}'


def _request_id(span: Span) -> str | None:
    for key in REQUEST_ID_KEYS:
        value = span.attributes.get(key)
        if value:
            return str(value)
    return None


def correlate(logs: Sequence[LogLine], spans: Sequence[Span]) -> Correlation:
    by_trace: dict[str, list[Span]] = {}
    by_request: dict[str, list[Span]] = {}
    for s in spans:
        by_trace.setdefault(s.trace_id, []).append(s)
        rid = _request_id(s)
        if rid:
            by_request.setdefault(rid, []).append(s)

    joined: list[tuple[str, str, str]] = []
    gaps: list[JoinGap] = []
    for line in logs:
        if line.trace_id:
            found = by_trace.get(line.trace_id, [])
            if found:
                joined += [(line.ref, s.ref, "trace_id") for s in found]
                continue
            if line.request_id and by_request.get(line.request_id):
                joined += [(line.ref, s.ref, "request_id") for s in by_request[line.request_id]]
                continue
            gaps.append(
                JoinGap(
                    line.ref,
                    f"log {line.ref} names trace {line.trace_id} but no span has it "
                    "(sampled out or dropped): a gap, not 'no problem'",
                    trace_query(line.trace_id),
                )
            )
        elif line.request_id:
            found = by_request.get(line.request_id, [])
            if found:
                joined += [(line.ref, s.ref, "request_id") for s in found]
            else:
                gaps.append(
                    JoinGap(
                        line.ref,
                        f"log {line.ref} request id {line.request_id} matches no span: a gap",
                        log_query(line),
                    )
                )

    servers = {s.service for s in spans if s.kind == "SERVER" and s.service}
    children = {(s.trace_id, s.parent_span_id) for s in spans if s.parent_span_id}
    orphans: list[Orphan] = []
    uninstrumented: set[str] = set()
    for s in spans:
        if s.kind != "CLIENT":
            continue
        upstream = from_span(s).upstream
        if (s.trace_id, s.span_id) not in children:
            if upstream and upstream in servers:
                obs = from_span(s)
                flag = f" {obs.flag}" if obs.flag else ""
                orphans.append(
                    Orphan(
                        s,
                        upstream,
                        f"orphan CLIENT span {s.ref}: {s.service} -> {upstream} {obs.http_status}{flag}, "
                        f"no SERVER span on {upstream}: the call never reached it (caller-side rejection)",
                    )
                )
            elif upstream:
                uninstrumented.add(upstream)
        roots = [x for x in by_trace.get(s.trace_id, []) if not x.parent_span_id and x.kind == "SERVER"]
        if not s.parent_span_id and roots:
            gaps.append(
                JoinGap(
                    s.ref,
                    f"span {s.ref} has no parent link inside trace {s.trace_id} (broken traceparent): "
                    "joined by trace id only",
                    span_query(s),
                )
            )
    return Correlation(joined, orphans, sorted(uninstrumented), gaps)


def with_joins(bundle: EvidenceBundle, corr: Correlation, subject: str) -> EvidenceBundle:
    """Add orphan CLIENT spans (supporting) and failed joins (gaps) to an evidence bundle."""
    have = {(i.kind, i.ref) for i in bundle.items}
    items = list(bundle.items)
    for o in corr.orphans:
        if ("span", o.span.ref) in have:
            items = [
                EvidenceItem(i.kind, i.ref, f"{i.label}; {o.note}", i.query, i.role, i.value, i.about)
                if (i.kind, i.ref) == ("span", o.span.ref)
                else i
                for i in items
            ]
        else:
            items.append(
                EvidenceItem("span", o.span.ref, o.note, span_query(o.span), "supports", about=subject)
            )
    for g in corr.gaps:
        items.append(EvidenceItem("query", None, g.note, g.query, "gap", about=g.ref))
    for u in corr.uninstrumented:
        items.append(
            EvidenceItem(
                "query",
                None,
                f"{u} emits no SERVER spans in this data: calls to it cannot be joined (not instrumented)",
                f'{{ resource.service.name = "{u}" && span:kind = server }}',
                "gap",
                about=u,
            )
        )
    return EvidenceBundle(items, list(bundle.missing))
