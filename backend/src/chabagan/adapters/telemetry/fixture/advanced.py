"""Reader for advanced fixtures (I–Q and variants).

72 h counters, OTLP traces/logs, change events from 4 sources.

Counters keep their nulls (scrape gaps) and resets exactly as written.
Change events from every source are mapped
to one `ChangeEvent` shape; the original record stays in `raw`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from chabagan.adapters.telemetry.fixture import otlp
from chabagan.adapters.telemetry.fixture.part1 import FixtureError, read_json
from chabagan.domain.attribution.principals import classify_principal
from chabagan.domain.shared.time import parse_instant
from chabagan.domain.telemetry.models import ChangeEvent, CounterSeries, Principal
from chabagan.domain.telemetry.objects import object_from_path, object_from_resource
from chabagan.domain.telemetry.run import FixtureBundle


def read_advanced(
    path: Path, *, kind: str, reading: str = "advanced", seed: int | None = None
) -> FixtureBundle:
    data = read_json(path)
    try:
        return _bundle(data, path, kind=kind, reading=reading, seed=seed)
    except (KeyError, TypeError, ValueError) as exc:
        raise FixtureError(f"{path}: missing or malformed field {exc}") from exc


def _bundle(data: dict[str, Any], path: Path, *, kind: str, reading: str, seed: int | None) -> FixtureBundle:
    window = data["window"]
    start = parse_instant(window["start"])
    end = parse_instant(window["end"])
    step = int(window.get("step_seconds", 60))
    context = data.get("context") or {}
    humans = context.get("human_principals", [])
    counters = [_counter(c, start, step) for c in data.get("counters", [])]
    gaps = [
        f"{c.name}{{{c.labels_key}}}: {c.missing_points} missing point(s)"
        for c in counters
        if c.missing_points
    ]
    tel = data.get("otlp") or {}
    spans = otlp.spans(tel.get("traces"))
    logs = otlp.logs(tel.get("logs"))
    if not spans:
        gaps.append("no trace spans in fixture")
    if not logs:
        gaps.append("no log records in fixture")
    changes = [_change(i, e, humans) for i, e in enumerate(data.get("change_events", []), start=1)]
    return FixtureBundle(
        scenario=str(data["scenario"]),
        title=str(data.get("title", "")),
        kind=kind,
        reading=reading,
        path=str(path),
        window_start=start,
        window_end=end,
        requests_per_second=None,
        context=context,
        counters=counters,
        logs=logs,
        spans=spans,
        changes=changes,
        notes=list(data.get("notes", [])),
        gaps=gaps,
        seed=seed,
    )


def _counter(c: dict[str, Any], start, step: int) -> CounterSeries:
    values = [None if v is None else float(v) for v in c["values"]]
    return CounterSeries(
        run_id="",
        name=str(c["name"]),
        labels={str(k): str(v) for k, v in (c.get("labels") or {}).items()},
        kind=str(c.get("type", "counter")),
        start=start,
        step_seconds=step,
        values=values,
    )


def _time(e: dict[str, Any], key: str):
    return parse_instant(e[key]) if e.get(key) else None


def _change(i: int, e: dict[str, Any], humans: list[str]) -> ChangeEvent:
    source = str(e["source"])
    at = parse_instant(e["at"])
    ref = str(e.get("id") or f"EVT-{i:04d}")
    common: dict[str, Any] = {"run_id": "", "ref": ref, "source": source, "raw": dict(e)}
    if source == "git":
        kind, name = object_from_path(e.get("path"))
        committed = _time(e, "committed_at") or at
        merged = _time(e, "merged_at")
        synced = _time(e, "synced_at")
        return ChangeEvent(
            **common,
            at=synced or merged or committed,
            repo=e.get("repo"),
            path=e.get("path"),
            object_kind=kind,
            object_name=name,
            field=e.get("field"),
            previous=_s(e.get("previous")),
            current=_s(e.get("current")),
            sha=e.get("sha"),
            author=classify_principal(e.get("author"), humans),
            merged_by=classify_principal(e.get("merged_by"), humans),
            signed=e.get("signed"),
            squash=e.get("squash"),
            message=e.get("message"),
            is_emergency=e.get("is_emergency"),
            change_record=e.get("change_record"),
            committed_at=committed,
            merged_at=merged,
            synced_at=synced,
        )
    if source == "gitops":
        controller = str(e.get("controller", ""))
        initiator = e.get("initiated_by") or controller
        return ChangeEvent(
            **common,
            at=at,
            object_kind=e.get("kind") or "Application",
            object_name=e.get("app") or e.get("name"),
            field=None,
            previous=None,
            current=_s(e.get("result")),
            sha=e.get("revision"),
            # A controller acting on its own (auto-sync, self-heal, reconcile) is automation by rule.
            author=Principal(f"{controller}:{initiator}", "bot") if initiator else None,
            message=" ".join(str(x) for x in (e.get("event"), e.get("image"), e.get("reason")) if x),
            synced_at=at,
        )
    if source == "k8s_audit":
        kind, name = object_from_resource(e.get("resource"))
        return ChangeEvent(
            **common,
            at=at,
            object_kind=kind,
            object_name=name,
            field=e.get("field"),
            previous=_s(e.get("previous")),
            current=_s(e.get("value")),
            author=classify_principal(e.get("user"), humans),
            message=" ".join(str(x) for x in (e.get("verb"), e.get("note")) if x),
        )
    if source == "feature_flag":
        return ChangeEvent(
            **common,
            at=at,
            object_kind="FeatureFlag",
            object_name=e.get("flag"),
            field="state",
            previous=_s(e.get("previous")),
            current=_s(e.get("current")),
            author=classify_principal(e.get("actor"), humans),
            message=e.get("provider"),
        )
    raise ValueError(f"unknown change source {source!r} in change_events[{i - 1}]")


def _s(value: Any) -> str | None:
    return None if value is None else str(value)
