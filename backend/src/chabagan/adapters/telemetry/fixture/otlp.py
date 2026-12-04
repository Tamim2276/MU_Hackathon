"""Anti-corruption layer for OTLP JSON traces and logs (advanced fixtures, live replay).

Vendor and legacy attribute names are mapped to one vocabulary before anything else sees them:
`Service_Name` -> `service.name`, `http.status_code` -> `http.response.status_code`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from chabagan.domain.telemetry.models import LogLine, Span

ATTRIBUTE_ALIASES: dict[str, str] = {
    "Service_Name": "service.name",
    "service_name": "service.name",
    "http.status_code": "http.response.status_code",
}
SPAN_KINDS = {0: "UNSPECIFIED", 1: "INTERNAL", 2: "SERVER", 3: "CLIENT", 4: "PRODUCER", 5: "CONSUMER"}
STATUS_CODES = {0: "UNSET", 1: "OK", 2: "ERROR"}


def any_value(v: dict[str, Any] | None) -> Any:
    """OTLP AnyValue -> plain Python value."""
    if not v:
        return None
    if "stringValue" in v:
        return v["stringValue"]
    if "intValue" in v:
        return int(v["intValue"])
    if "doubleValue" in v:
        return float(v["doubleValue"])
    if "boolValue" in v:
        return bool(v["boolValue"])
    if "arrayValue" in v:
        return [any_value(x) for x in v["arrayValue"].get("values", [])]
    if "kvlistValue" in v:
        return attributes(v["kvlistValue"].get("values", []))
    return None


def attributes(items: list[dict[str, Any]] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in items or []:
        key = ATTRIBUTE_ALIASES.get(item["key"], item["key"])
        out[key] = any_value(item.get("value"))
    return out


def nanos(value: Any) -> datetime | None:
    if value in (None, "", "0", 0):
        return None
    return datetime.fromtimestamp(int(value) / 1e9, tz=UTC)


def _enum(value: Any, table: dict[int, str], default: str) -> str:
    if isinstance(value, str) and not value.isdigit():
        return value.removeprefix("SPAN_KIND_").removeprefix("STATUS_CODE_").upper()
    try:
        return table.get(int(value), default)
    except (TypeError, ValueError):
        return default


def spans(doc: dict[str, Any] | None, run_id: str = "") -> list[Span]:
    out: list[Span] = []
    for rs in (doc or {}).get("resourceSpans", []):
        resource = attributes(rs.get("resource", {}).get("attributes"))
        for ss in rs.get("scopeSpans", []):
            for s in ss.get("spans", []):
                attrs = attributes(s.get("attributes"))
                service = attrs.pop("service.name", None) or resource.get("service.name")
                out.append(
                    Span(
                        run_id=run_id,
                        ref=f"SPN-{len(out) + 1:04d}",
                        trace_id=str(s.get("traceId", "")),
                        span_id=str(s.get("spanId", "")),
                        parent_span_id=s.get("parentSpanId") or None,
                        service=service,
                        kind=_enum(s.get("kind"), SPAN_KINDS, "UNSPECIFIED"),
                        status=_enum((s.get("status") or {}).get("code", 0), STATUS_CODES, "UNSET"),
                        start=nanos(s.get("startTimeUnixNano")),
                        end=nanos(s.get("endTimeUnixNano")),
                        attributes={"name": s.get("name"), **attrs},
                    )
                )
    return out


def logs(doc: dict[str, Any] | None, run_id: str = "") -> list[LogLine]:
    out: list[LogLine] = []
    for rl in (doc or {}).get("resourceLogs", []):
        resource = attributes(rl.get("resource", {}).get("attributes"))
        for sl in rl.get("scopeLogs", []):
            for r in sl.get("logRecords", []):
                attrs = attributes(r.get("attributes"))
                service = attrs.pop("service.name", None) or resource.get("service.name")
                body = any_value(r.get("body"))
                out.append(
                    LogLine(
                        run_id=run_id,
                        ref=f"LOG-{len(out) + 1:04d}",
                        ts=nanos(r.get("timeUnixNano")) or nanos(r.get("observedTimeUnixNano")),
                        service=service,
                        level=(r.get("severityText") or None),
                        message="" if body is None else str(body),
                        trace_id=r.get("traceId") or None,
                        request_id=attrs.get("request_id"),
                        response_flags=attrs.get("response_flags"),
                        reporter=attrs.get("reporter"),
                        upstream_cluster=attrs.get("upstream_cluster"),
                        attributes=attrs,
                    )
                )
    return out
