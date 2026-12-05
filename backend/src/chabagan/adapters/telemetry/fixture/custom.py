"""Custom incident (contract C3): build one compact fixture from a short form, then store it like an upload.

The form names a service, a problem, an error rate, when it starts, the traffic and the change that was made.
The fixture follows the organiser compact shape: request rows at the edge, edge totals, the problem's own
signals, a few logs and a trace, and the change as a config revision. The platform topology (`context`) is
copied from the bundled fixtures; the signals come from the mechanism catalogue (`problem` is one of its ids).

`problem: "other"` writes no mechanism signal at all, so attribution has nothing that explains the change and
must decline. The change message is stored as given: if it speaks to an AI, the attribution guard flags it.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import Any

from chabagan.adapters.telemetry.fixture.catalogue import FixtureCatalogue
from chabagan.adapters.telemetry.fixture.part1 import read_json
from chabagan.domain.attribution.mechanisms import CATALOGUE, Mechanism
from chabagan.domain.shared.time import parse_instant

OTHER = "other"
WINDOW_SECONDS = 300
CANARY = "canary"
STATUS = {"UO": 503, "UH": 503, "URX": 503, "RL": 429, "UT": 504, "NONE": 500}
LOG_TEXT = {
    "UO": "upstream connect error or disconnect/reset before headers. reset reason: overflow",
    "UH": "no healthy upstream",
    "URX": "upstream retries exhausted",
    "RL": "local_rate_limited",
    "UT": "upstream request timeout",
    "NONE": "upstream returned an application error",
}
REPOS = {"FeatureFlag": "infra/flags", "ConfigMap": "infra/services"}


class CustomIncidentError(ValueError):
    def __init__(self, errors: list[dict[str, str]]) -> None:
        super().__init__("; ".join(f"{e['field']}: {e['problem']}" for e in errors))
        self.errors = errors


def problems() -> list[dict[str, Any]]:
    """What the form may ask for: every mechanism attribution knows, plus `other`."""
    out = [
        {
            "id": m.id,
            "field": m.field,
            "object_kinds": list(m.object_kinds),
            "direction": m.direction,
            "explains": m.explains,
        }
        for m in CATALOGUE
    ]
    return out + [
        {
            "id": OTHER,
            "field": None,
            "object_kinds": [],
            "direction": "any",
            "explains": "a problem the platform has no mechanism for: it must decline (NEEDS_REVIEW)",
        }
    ]


def _mechanism(problem: str) -> Mechanism | None:
    return next((m for m in CATALOGUE if m.id == problem), None)


def _template(bundled: FixtureCatalogue) -> tuple[dict[str, Any], str]:
    """The bundled topology and window start (the first Part I or corrected fixture)."""
    for e in bundled.entries():
        if e.reading in ("part1", "corrected"):
            data = read_json(bundled.root / e.file)
            return dict(data.get("context") or {}), str(data["window"]["start"])
    raise CustomIncidentError(
        [{"field": "service", "problem": "no bundled fixture to take the topology from"}]
    )


def _edge(context: dict[str, Any]) -> tuple[str, str]:
    path = context.get("edge_path") or []
    strings = [p for p in path if isinstance(p, str)]
    if len(strings) < 2:
        raise CustomIncidentError([{"field": "service", "problem": "the bundled topology has no edge path"}])
    return strings[0], strings[1]


def _iso(start: str, seconds: float) -> str:
    return (parse_instant(start) + timedelta(seconds=seconds)).isoformat()


def build(form: dict[str, Any], bundled: FixtureCatalogue) -> dict[str, Any]:
    """The compact fixture for this form (validated by the router's schema first)."""
    context, start = _template(bundled)
    source, edge_service = _edge(context)
    services = {s.get("id") for s in context.get("services", [])}
    problem = str(form["problem"])
    mech = _mechanism(problem)
    errors: list[dict[str, str]] = []
    if mech is None and problem != OTHER:
        errors.append(
            {"field": "problem", "problem": f"unknown; one of {', '.join(p['id'] for p in problems())}"}
        )
    if form["service"] not in services or form["service"] in (source, edge_service):
        upstreams = sorted(s for s in services if s not in (source, edge_service))
        errors.append(
            {"field": "service", "problem": f"not an upstream service; one of {', '.join(upstreams)}"}
        )
    change = form["change"]
    if mech is not None and change["object_kind"] not in mech.object_kinds:
        errors.append(
            {"field": "change.object_kind", "problem": f"{problem} needs {' or '.join(mech.object_kinds)}"}
        )
    if errors:
        raise CustomIncidentError(errors)

    svc, rps = str(form["service"]), int(form["requests_per_second"])
    onset, share = int(form["starts_after_seconds"]), float(form["error_percent"]) / 100.0
    mode = mech.failure_modes[0] if mech else "NONE"
    status = STATUS.get(mode, 500)
    canary = bool(mech and mech.subset_signal)
    route = "/v1/custom/request"
    digest = hashlib.sha256(json.dumps(form, sort_keys=True).encode()).hexdigest()

    rows, failed, canary_rows, canary_failed, k = [], 0, 0, 0, 0
    for n in range(rps * WINDOW_SECONDS):
        t = n // rps
        is_canary = canary and (n % 1000) < round(share * 1000)
        bad = False
        if t >= onset:
            if canary:
                bad = is_canary
            else:
                bad = int((k + 1) * share) > int(k * share)  # spread the errors evenly
                k += 1
        failed += bad
        canary_rows += is_canary
        canary_failed += is_canary and bad
        rows.append(
            [t, route, edge_service, "error" if bad else "success", 1, is_canary, False, 480 if bad else 40]
        )

    cluster = f"outbound|8080||{svc}.default.svc.cluster.local"
    end = _iso(start, WINDOW_SECONDS)
    win = {"window_start": start, "window_end": end}
    edge = {"service": edge_service, "source": source}
    metrics: list[dict[str, Any]] = [
        {"id": "MET-C1", "name": "http_requests_total", "labels": edge, **win, "value": len(rows)},
        {"id": "MET-C2", "name": "http_requests_errors_total", "labels": edge, **win, "value": failed},
    ]
    if canary:
        for i, (roll, total, bad) in enumerate(
            (
                (CANARY, canary_rows, canary_failed),
                ("stable", len(rows) - canary_rows, failed - canary_failed),
            ),
            start=3,
        ):
            metrics += [
                {
                    "id": f"MET-C{i}T",
                    "name": "http_requests_total",
                    "labels": {**edge, "rollout": roll},
                    **win,
                    "value": total,
                },
                {
                    "id": f"MET-C{i}E",
                    "name": "http_requests_errors_total",
                    "labels": {**edge, "rollout": roll},
                    **win,
                    "value": bad,
                },
            ]
    elif mech is not None:
        for i, name in enumerate(mech.signals, start=3):
            labels = (
                {"workload": source}
                if mech.path_level
                else {"cluster": cluster, "reporter": "source", "workload": edge_service}
            )
            metrics.append({"id": f"MET-C{i}", "name": name, "labels": labels, **win, "value": failed})
    flags = mode if mode != "NONE" else "-"
    reporters = ("source", "destination") if mode == "NONE" else ("source",)
    for j, reporter in enumerate(reporters, start=1):
        metrics.append(
            {
                "id": f"MET-CI{j}",
                "name": "istio_requests_total",
                "labels": {
                    "reporter": reporter,
                    "source_workload": edge_service,
                    "destination_service": svc,
                    "response_code": str(status),
                    "response_flags": flags,
                },
                **win,
                "value": failed,
            }
        )

    first_bad = _iso(start, max(onset, 0) + 5)
    said = {"lib": "envoy-proxy", "msg": LOG_TEXT.get(mode, ""), "upstream": svc, "code": status}
    message = json.dumps(said | ({"subset": CANARY} if canary else {}))
    logs = [
        {
            "id": "LOG-C1",
            "timestamp": first_bad,
            "service": edge_service,
            "level": "warn",
            "message": message,
            "trace_id": "tr-c01",
        },
        {
            "id": "LOG-C2",
            "timestamp": _iso(start, max(onset, 0) + 6),
            "service": edge_service,
            "level": "warn",
            "message": message,
            "trace_id": "tr-c02",
        },
    ]
    attrs = {"http.response.status_code": status, "server.address": svc, "upstream_cluster": cluster}
    if mode != "NONE":
        attrs["response_flags"] = mode
    if canary:
        attrs["subset"] = CANARY  # only the canary subset fails
    spans = [
        {
            "id": "SPN-C1",
            "trace_id": "tr-c01",
            "span_id": "c1-root",
            "parent_span_id": None,
            "service": source,
            "span_kind": "SERVER",
            "status_code": "ERROR",
            "attributes": {"http.route": route, "http.response.status_code": status},
        },
        {
            "id": "SPN-C2",
            "trace_id": "tr-c01",
            "span_id": "c1-cli",
            "parent_span_id": "c1-root",
            "service": edge_service,
            "span_kind": "CLIENT",
            "status_code": "ERROR",
            "attributes": attrs,
        },
    ]
    if mode == "NONE":
        spans.append(
            {
                "id": "SPN-C3",
                "trace_id": "tr-c01",
                "span_id": "c1-srv",
                "parent_span_id": "c1-cli",
                "service": svc,
                "span_kind": "SERVER",
                "status_code": "ERROR",
                "attributes": {"http.response.status_code": status},
            }
        )

    kind, name = str(change["object_kind"]), str(change["object_name"])
    revision = {
        "id": "CFG-C1",
        "repository": REPOS.get(kind, "infra/mesh"),
        "path": f"{kind.lower()}s/{name}.yaml",
        "object_kind": kind,
        "object_name": name,
        "field": str(change["field"]),
        "previous_value": str(change["previous_value"]),
        "current_value": str(change["current_value"]),
        "commit_sha": digest[:7],
        "author": str(change["author"]),
        "committed_at": _iso(start, max(onset - 60, -120)),
        "message": str(change["message"]),
        "is_emergency": False,
    }
    return {
        "scenario": f"custom-{digest[:6]}",
        "title": str(form["name"]),
        "window": {"start": start, "end": end, "requests_per_second": rps},
        "context": context,
        "request_observations": {
            "columns": [
                "timestamp",
                "route",
                "service",
                "outcome",
                "attempt_number",
                "is_canary",
                "mesh_rejected",
                "latency_ms",
            ],
            "rows": rows,
            "notes": ["built from the custom-incident form (contract C3)"],
        },
        "metric_series": metrics,
        "log_lines": logs,
        "trace_spans": spans,
        "config_revisions": [revision],
    }
