"""Reader for Part I and corrected fixtures (`fixtures/scenario-X.compact.json`, `fixtures/corrected/...`).

Derives `seq` (one-based row position) and absolute `ts` (window.start + offset seconds).
Unknown services are kept as they are and flagged — never mapped to a known service (ET-13).
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from chabagan.domain.attribution.principals import classify_principal
from chabagan.domain.shared.time import parse_instant
from chabagan.domain.telemetry.models import (
    ChangeEvent,
    LogLine,
    MetricSample,
    RequestObservation,
    Span,
)
from chabagan.domain.telemetry.objects import object_from_path
from chabagan.domain.telemetry.run import FixtureBundle

REQUEST_COLUMNS = (
    "timestamp",
    "route",
    "service",
    "outcome",
    "attempt_number",
    "is_canary",
    "mesh_rejected",
    "latency_ms",
)


class FixtureError(ValueError):
    """The fixture file cannot be read; the message names the file and the problem."""


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return bool(value)


def _none(value: Any) -> Any:
    return None if value in (None, "None", "null", "") else value


def _parse_message(message: str) -> dict[str, Any]:
    """Structured fields when the raw message is a JSON object; otherwise nothing. The raw text is kept."""
    text = message.strip()
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FixtureError(f"{path}: file not found") from exc
    except ValueError as exc:
        raise FixtureError(f"{path}: not valid JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise FixtureError(f"{path}: top level must be an object")
    return data


def read_compact(path: Path, *, kind: str, reading: str, seed: int | None = None) -> FixtureBundle:
    data = read_json(path)
    try:
        return _bundle(data, path, kind=kind, reading=reading, seed=seed)
    except (KeyError, TypeError, IndexError) as exc:
        raise FixtureError(f"{path}: missing or malformed field {exc}") from exc


def _bundle(data: dict[str, Any], path: Path, *, kind: str, reading: str, seed: int | None) -> FixtureBundle:
    window = data["window"]
    start = parse_instant(window["start"])
    end = parse_instant(window["end"])
    context = data.get("context") or {}
    known = {s["id"] for s in context.get("services", [])}
    humans = context.get("human_principals", [])

    requests, unknown = _requests(data["request_observations"], start, known)
    gaps = [f"unknown service in request rows: {s} (kept, not mapped)" for s in unknown]
    rps = window.get("requests_per_second")
    return FixtureBundle(
        scenario=str(data["scenario"]),
        title=str(data.get("title", "")),
        kind=kind,
        reading=reading,
        path=str(path),
        window_start=start,
        window_end=end,
        requests_per_second=float(rps) if rps is not None else None,
        context=context,
        requests=requests,
        metrics=[_metric(m) for m in data.get("metric_series", [])],
        logs=[_log(x) for x in data.get("log_lines", [])],
        spans=[_span(s) for s in data.get("trace_spans", [])],
        changes=[_revision(r, humans) for r in data.get("config_revisions", [])],
        notes=list(data.get("corrections", [])) + ([data["errata"]] if data.get("errata") else []),
        gaps=gaps,
        unknown_services=unknown,
        seed=seed,
    )


def _requests(block: dict[str, Any], start, known: set[str]) -> tuple[list[RequestObservation], list[str]]:
    columns = block["columns"]
    missing = [c for c in REQUEST_COLUMNS if c not in columns and c != "latency_ms"]
    if missing:
        raise KeyError(f"request_observations.columns lacks {missing}")
    idx = {c: columns.index(c) for c in columns}
    has_latency = "latency_ms" in idx
    out: list[RequestObservation] = []
    unknown: list[str] = []
    for seq, row in enumerate(block["rows"], start=1):
        service = str(row[idx["service"]])
        if known and service not in known and service not in unknown:
            unknown.append(service)
        out.append(
            RequestObservation(
                run_id="",
                seq=seq,
                ts=start + timedelta(seconds=float(row[idx["timestamp"]])),
                route=str(row[idx["route"]]),
                service=service,
                outcome=str(row[idx["outcome"]]),
                attempt_number=int(row[idx["attempt_number"]]),
                is_canary=_bool(row[idx["is_canary"]]),
                mesh_rejected=_bool(row[idx["mesh_rejected"]]),
                latency_ms=int(row[idx["latency_ms"]])
                if has_latency and row[idx["latency_ms"]] is not None
                else None,
            )
        )
    return out, unknown


def _metric(m: dict[str, Any]) -> MetricSample:
    return MetricSample(
        run_id="",
        ref=str(m["id"]),
        name=str(m["name"]),
        labels={str(k): str(v) for k, v in (m.get("labels") or {}).items()},
        window_start=parse_instant(m["window_start"]),
        window_end=parse_instant(m["window_end"]),
        value=float(m["value"]),
    )


def _log(x: dict[str, Any]) -> LogLine:
    message = str(x.get("message", ""))
    return LogLine(
        run_id="",
        ref=str(x["id"]),
        ts=parse_instant(x["timestamp"]),
        service=_none(x.get("service")),
        level=_none(x.get("level")),
        message=message,
        trace_id=_none(x.get("trace_id")),
        request_id=_none(x.get("request_id")),
        response_flags=_none(x.get("response_flags")),
        reporter=_none(x.get("reporter")),
        upstream_cluster=_none(x.get("upstream_cluster")),
        attributes=_parse_message(message),
    )


def _span(s: dict[str, Any]) -> Span:
    return Span(
        run_id="",
        ref=str(s["id"]),
        trace_id=str(s["trace_id"]),
        span_id=str(s["span_id"]),
        parent_span_id=_none(s.get("parent_span_id")),
        service=_none(s.get("service")),
        kind=str(s.get("span_kind", "UNSPECIFIED")).upper(),
        status=str(s.get("status_code", "UNSET")).upper(),
        start=parse_instant(s["start"]) if s.get("start") else None,
        end=parse_instant(s["end"]) if s.get("end") else None,
        attributes=dict(s.get("attributes") or {}),
    )


def _revision(r: dict[str, Any], humans: list[str]) -> ChangeEvent:
    committed = parse_instant(r["committed_at"]) if r.get("committed_at") else None
    merged = parse_instant(r["merged_at"]) if r.get("merged_at") else None
    synced = parse_instant(r["synced_at"]) if r.get("synced_at") else None
    effective = synced or merged or committed
    if effective is None:
        raise KeyError(f"config revision {r.get('id')} has no time")
    kind, name = r.get("object_kind"), r.get("object_name")
    if not (kind and name):
        kind, name = object_from_path(r.get("path"))
    return ChangeEvent(
        run_id="",
        ref=str(r["id"]),
        source="git",
        at=effective,
        repo=r.get("repository"),
        path=r.get("path"),
        object_kind=kind,
        object_name=name,
        field=r.get("field"),
        previous=_str_or_none(r.get("previous_value")),
        current=_str_or_none(r.get("current_value")),
        sha=r.get("commit_sha"),
        author=classify_principal(r.get("author"), humans),
        merged_by=classify_principal(r.get("merged_by"), humans),
        message=r.get("message"),
        is_emergency=_bool(r["is_emergency"]) if "is_emergency" in r else None,
        committed_at=committed,
        merged_at=merged,
        synced_at=synced,
        raw=dict(r),
    )


def _str_or_none(value: Any) -> str | None:
    return None if value is None else str(value)
