"""Evidence reads (Y5 S6): observations, one item by ref, revisions, re-running an evidence query.

Read through the telemetry ports, always scoped by run (`/evidence/{run_id}/{ref}`). Log messages and
commit messages are returned as data and marked untrusted; nothing in them is acted on.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from chabagan.application.ports.analysis import AttributionStore
from chabagan.application.ports.telemetry import (
    ChangeEventQuery,
    LogQuery,
    MetricsQuery,
    RunRepository,
    TraceQuery,
)
from chabagan.domain.attribution.evidence import change_query, log_query, metric_query, span_query
from chabagan.domain.attribution.query import parse
from chabagan.domain.shared.errors import NotFound, ValidationFailed
from chabagan.domain.telemetry.models import ChangeEvent, LogLine, Span

EARLIEST = datetime(1970, 1, 1, tzinfo=UTC)
LATEST = datetime(2100, 1, 1, tzinfo=UTC)
OBSERVATION_KINDS = ("requests", "metrics", "logs", "spans")
MAX_LIMIT = 1000


class EvidenceReader:
    def __init__(
        self,
        metrics: MetricsQuery,
        logs: LogQuery,
        traces: TraceQuery,
        changes: ChangeEventQuery,
        runs: RunRepository,
        attributions: AttributionStore,
    ) -> None:
        self.metrics, self.logs, self.traces, self.changes = metrics, logs, traces, changes
        self.runs, self.attributions = runs, attributions

    def _run(self, run_id: str) -> Any:
        run = self.runs.get(run_id)
        if run is None:
            raise NotFound("run", run_id)
        return run

    # ---- GET /observations --------------------------------------------------------------------------------

    def observations(
        self,
        run_id: str,
        kind: str,
        start: datetime | None = None,
        end: datetime | None = None,
        service: str | None = None,
        trace_id: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> dict[str, Any]:
        run = self._run(run_id)
        if kind not in OBSERVATION_KINDS:
            raise ValidationFailed("kind", f"use one of {', '.join(OBSERVATION_KINDS)}")
        if not 1 <= limit <= MAX_LIMIT:
            raise ValidationFailed("limit", f"must be between 1 and {MAX_LIMIT}")
        lo = start or run.window_start
        hi = end or run.clock_at or run.window_end
        if hi < lo:
            raise ValidationFailed("to", "'to' is before 'from'")
        if kind == "requests":
            res = self.metrics.requests(run_id, lo, hi)
            items: list[Any] = [r for r in res.items if service is None or r.service == service]
        elif kind == "metrics":
            res = self.metrics.window_metrics(run_id, labels={"service": service} if service else None)
            items = [m for m in res.items if m.window_start >= lo and m.window_end <= hi]
        elif kind == "logs":
            res = self.logs.logs(run_id, lo, hi, service=service, trace_id=trace_id)
            items = list(res.items)
        else:
            res = self.traces.spans(run_id, lo, hi, service=service, trace_id=trace_id)
            items = list(res.items)
        page = items[offset : offset + limit]
        return {
            "run_id": run_id,
            "kind": kind,
            "from": lo,
            "to": hi,
            "total": len(items),
            "offset": offset,
            "limit": limit,
            "items": page,
            "backend": res.backend,
            "query": res.query,
            "gaps": list(res.gaps),
            "degraded": res.degraded,
            "untrusted_fields": ["message"] if kind == "logs" else [],
        }

    # ---- GET /evidence/{run_id}/{ref} ---------------------------------------------------------------------

    def item(self, run_id: str, ref: str) -> dict[str, Any]:
        self._run(run_id)
        found = self._find(run_id, ref)
        if found is None:
            raise NotFound("evidence item", f"{run_id}/{ref}")
        kind, obj, query, extra = found
        cited = [
            {"attribution_id": a.get("id"), "incident_id": a.get("incident_id"), "role": i.get("role"),
             "label": i.get("label")}
            for a in self.attributions.list(run_id)
            for i in a.get("evidence", [])
            if i.get("ref") == ref
        ]  # fmt: skip
        return {
            "run_id": run_id,
            "ref": ref,
            "kind": kind,
            "item": obj,
            "query": query,
            "cited_by": cited,
            **extra,
        }

    def _find(self, run_id: str, ref: str) -> tuple[str, Any, str, dict[str, Any]] | None:
        for m in self.metrics.window_metrics(run_id).items:
            if m.ref == ref:
                return "metric", m, metric_query(m), {}
        for line in self.logs.logs(run_id, EARLIEST, LATEST).items:
            if line.ref == ref:
                return "log", line, log_query(line), {"untrusted_fields": ["message"]}
        spans = self.traces.spans(run_id, EARLIEST, LATEST).items
        for s in spans:
            if s.ref == ref:
                return "span", s, span_query(s), {"related": _relatives(s, spans)}
        for c in self.changes.changes(run_id, EARLIEST, LATEST).items:
            if c.ref == ref:
                return "change", c, change_query(c), {"untrusted_fields": ["message"]}
        if ref.startswith("REQ-"):
            run = self._run(run_id)
            for r in self.metrics.requests(run_id, run.window_start, LATEST).items:
                if r.id == ref:
                    return "request", r, f'requests{{run_id="{run_id}",seq="{r.seq}"}}', {}
        return None

    # ---- GET /revisions -----------------------------------------------------------------------------------

    def revisions(
        self,
        run_id: str,
        path: str | None = None,
        object_name: str | None = None,
        source: str | None = None,
    ) -> dict[str, Any]:
        self._run(run_id)
        res = self.changes.changes(run_id, EARLIEST, LATEST, sources=frozenset([source]) if source else None)
        items = [
            c
            for c in res.items
            if (path is None or (c.path or "").startswith(path))
            and (object_name is None or object_name in (c.object_name, c.target))
        ]
        return {
            "run_id": run_id,
            "total": len(items),
            "items": [_revision(c) for c in sorted(items, key=lambda c: (c.at, c.ref))],
            "sources": self.changes.sources(),
            "backend": res.backend,
            "query": res.query,
            "untrusted_fields": ["message"],
        }

    # ---- GET /query ---------------------------------------------------------------------------------------

    def run_query(self, run_id: str, q: str, lang: str | None = None) -> dict[str, Any]:
        self._run(run_id)
        eq = parse(q, lang)
        lo, hi = eq.start or EARLIEST, eq.end or LATEST
        sel, flt = eq.selectors, eq.filters
        if eq.kind == "metric":
            res = self.metrics.window_metrics(run_id, eq.name, sel or None)
            items: list[Any] = [m for m in res.items if m.window_start >= lo and m.window_end <= hi]
        elif eq.kind == "log":
            res = self.logs.logs(run_id, lo, hi, service=sel.get("service"), trace_id=flt.get("trace_id"))
            items = [x for x in res.items if _match(x, flt, ("request_id", "ref"))]
        elif eq.kind == "span":
            res = self.traces.spans(run_id, lo, hi, trace_id=sel.get("trace_id"), service=sel.get("service"))
            items = [s for s in res.items if "span_id" not in sel or s.span_id == sel["span_id"]]
        else:
            res = self.changes.changes(
                run_id, lo, hi, sources=frozenset([sel["source"]]) if "source" in sel else None
            )
            items = [
                c
                for c in res.items
                if ("object" not in sel or c.target == sel["object"])
                and ("field" not in sel or c.field == sel["field"])
            ]
        return {
            "run_id": run_id,
            "lang": lang,
            "q": eq.text,
            "kind": eq.kind,
            "count": len(items),
            "items": items,
            "refs": [getattr(i, "ref", None) for i in items],
            "backend": res.backend,
            "adapter_query": res.query,
            "gaps": list(res.gaps),
            "degraded": res.degraded,
        }

    # ---- attribution bodies -------------------------------------------------------------------------------

    def attribution(self, attribution_id: str) -> dict[str, Any]:
        body = self.attributions.get(attribution_id)
        if body is None:
            raise NotFound("attribution", attribution_id)
        return body

    def for_incident(self, incident_id: str) -> dict[str, Any]:
        body = self.attributions.latest(incident_id)
        if body is None:
            raise NotFound("attribution for incident", incident_id)
        return body


def _match(x: LogLine, flt: dict[str, str], keys: tuple[str, ...]) -> bool:
    return all(str(getattr(x, k, None)) == flt[k] for k in keys if k in flt)


def _relatives(span: Span, spans: list[Span]) -> dict[str, Any]:
    same = [s for s in spans if s.trace_id == span.trace_id]
    return {
        "parent": next((s.ref for s in same if s.span_id == span.parent_span_id), None),
        "children": [s.ref for s in same if s.parent_span_id == span.span_id],
        "trace": [s.ref for s in same],
    }


def _revision(c: ChangeEvent) -> dict[str, Any]:
    return {
        "ref": c.ref,
        "source": c.source,
        "object": c.target,
        "path": c.path,
        "repo": c.repo,
        "field": c.field,
        "previous": c.previous,
        "current": c.current,
        "sha": c.sha,
        "author": c.author,
        "merged_by": c.merged_by,
        "signed": c.signed,
        "squash": c.squash,
        "message": c.message,
        "is_emergency": c.is_emergency,
        "change_record": c.change_record,
        "committed_at": c.committed_at,
        "merged_at": c.merged_at,
        "synced_at": c.synced_at,
        "effective_at": c.at,
    }
