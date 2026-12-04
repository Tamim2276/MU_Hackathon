"""TraceQuery over Tempo (R7/R9 live path): TraceQL search, then each trace fetched as OTLP JSON.

The number of traces fetched per call is capped (`MAX_TRACES`) so one analysis stays within its query budget.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from typing import Any

from chabagan.adapters.telemetry.live.http import Backend
from chabagan.application.ports.telemetry import QueryResult
from chabagan.domain.telemetry.models import Span

MAX_TRACES = 10
KINDS = {1: "INTERNAL", 2: "SERVER", 3: "CLIENT", 4: "PRODUCER", 5: "CONSUMER"}
STATUS = {0: "UNSET", 1: "OK", 2: "ERROR"}


def traceql(run_id: str, service: str | None, errors_only: bool) -> str:
    conds = [f'resource.run.id = "{run_id}"']
    if service:
        conds.append(f'resource.service.name = "{service}"')
    if errors_only:
        conds.append("status = error")
    return "{ " + " && ".join(conds) + " }"


def _hex(v: str | None) -> str | None:
    """OTLP JSON ids may be hex (Tempo) or base64 (protobuf JSON); always return lower-case hex."""
    if not v:
        return None
    try:
        int(v, 16)
        return v.lower()
    except ValueError:
        return base64.b64decode(v).hex()


def _attr_value(v: dict[str, Any]) -> Any:
    for key in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if key in v:
            return v[key]
    return v


def _attrs(items: list[dict[str, Any]] | None) -> dict[str, Any]:
    return {a["key"]: _attr_value(a.get("value", {})) for a in items or []}


def _kind(v: Any) -> str:
    if isinstance(v, int):
        return KINDS.get(v, "UNSPECIFIED")
    return str(v).replace("SPAN_KIND_", "")


def _status(v: Any) -> str:
    code = (v or {}).get("code", 0)
    if isinstance(code, int):
        return STATUS.get(code, "UNSET")
    return str(code).replace("STATUS_CODE_", "")


def _ts(ns: Any) -> datetime | None:
    return None if ns in (None, "", 0, "0") else datetime.fromtimestamp(int(ns) / 1e9, UTC)


def spans_from_otlp(run_id: str, trace: dict[str, Any], start_ref: int = 1) -> list[Span]:
    out: list[Span] = []
    batches = trace.get("batches") or trace.get("resourceSpans") or []
    for batch in batches:
        resource = _attrs((batch.get("resource") or {}).get("attributes"))
        for scope in batch.get("scopeSpans") or batch.get("instrumentationLibrarySpans") or []:
            for s in scope.get("spans", []):
                attrs = {**resource, **_attrs(s.get("attributes"))}
                out.append(
                    Span(
                        run_id=run_id,
                        ref=str(attrs.get("span.ref") or f"TEMPO-{start_ref + len(out):04d}"),
                        trace_id=_hex(s.get("traceId")) or "",
                        span_id=_hex(s.get("spanId")) or "",
                        parent_span_id=_hex(s.get("parentSpanId")),
                        service=resource.get("service.name"),
                        kind=_kind(s.get("kind")),
                        status=_status(s.get("status")),
                        start=_ts(s.get("startTimeUnixNano")),
                        end=_ts(s.get("endTimeUnixNano")),
                        attributes=attrs,
                    )
                )
    return out


class TempoTraces:
    backend_name = "tempo"

    def __init__(self, backend: Backend) -> None:
        self.backend = backend

    def spans(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        trace_id: str | None = None,
        service: str | None = None,
        errors_only: bool = False,
    ) -> QueryResult[Span]:
        gaps: list[str] = []
        if trace_id:
            query = f"trace {trace_id}"
            ids = [trace_id]
        else:
            query = traceql(run_id, service, errors_only)
            found = self.backend.get_json(
                "/api/search",
                {
                    "q": query,
                    "start": int(start.timestamp()),
                    "end": int(end.timestamp()),
                    "limit": MAX_TRACES,
                },
            )
            ids = [t.get("traceID") for t in (found.get("traces") or []) if t.get("traceID")]
            if len(ids) >= MAX_TRACES:
                gaps.append(f"only the first {MAX_TRACES} traces were fetched (query budget)")
        items: list[Span] = []
        for tid in ids[:MAX_TRACES]:
            items.extend(spans_from_otlp(run_id, self.backend.get_json(f"/api/traces/{tid}"), len(items) + 1))
        if errors_only:
            items = [s for s in items if s.status == "ERROR"]
        if service and trace_id:
            items = [s for s in items if s.service == service]
        if not items:
            gaps.append(f"no spans for {query}")
        return QueryResult(items, self.backend_name, query, gaps=gaps)
