"""SLO export (R8, BUILD_PLAN 4.8): OpenSLO v1 documents and Prometheus recording + multi-window burn alerts.

Built from the same SloConfig the evaluator uses, so the export always matches what the platform decides:
objective, window, budgeting method, ladder tiers and factors all come from config/slo.yaml.
"""

from __future__ import annotations

from typing import Any

from chabagan.domain.shared.time import format_duration
from chabagan.domain.slo.config import SloConfig

_REQ = "istio_requests_total"
_BUCKET = "istio_request_duration_milliseconds_bucket"


def _metric_name(service: str) -> str:
    return service.replace("-", "_")


def availability_queries(service: str, window: str = "{{window}}") -> dict[str, str]:
    """good / bad / total as PromQL (same series the counters evaluator reads)."""
    dest = f'reporter="destination",destination_service="{service}"'
    caller = f'reporter=~"source|waypoint",source_workload="{service}"'
    good = f'sum(rate({_REQ}{{{dest},response_code!~"5.."}}[{window}]))'
    bad = (
        f'(sum(rate({_REQ}{{{dest},response_code=~"5.."}}[{window}]))'
        f' + sum(rate({_REQ}{{{caller},response_code=~"5.."}}[{window}])))'
    )
    return {"good": good, "bad": bad, "total": f"({good} + {bad})"}


def _bucket_rate(sel: str, le: str) -> str:
    return f'sum(rate({_BUCKET}{{{sel},le="{le}"}}[1m]))'


def _budgeting(method: str) -> str:
    return "Timeslices" if method == "timeslices" else "Occurrences"


def openslo(cfg: SloConfig) -> list[dict[str, Any]]:
    window = f"{cfg.window_days}d"
    q = availability_queries(cfg.service, "1m")
    docs: list[dict[str, Any]] = [
        {
            "apiVersion": "openslo/v1",
            "kind": "Service",
            "metadata": {"name": cfg.service, "displayName": cfg.service},
            "spec": {"description": f"measured at {cfg.measured_at or 'the edge'}"},
        },
        {
            "apiVersion": "openslo/v1",
            "kind": "SLO",
            "metadata": {"name": f"{cfg.service}-availability", "displayName": f"{cfg.service} availability"},
            "spec": {
                "service": cfg.service,
                "indicator": {
                    "metadata": {"name": f"{cfg.service}-good-requests"},
                    "spec": {
                        "ratioMetric": {
                            "counter": True,
                            "good": {"metricSource": {"type": "Prometheus", "spec": {"query": q["good"]}}},
                            "total": {"metricSource": {"type": "Prometheus", "spec": {"query": q["total"]}}},
                        }
                    },
                },
                "timeWindow": [{"duration": window, "isRolling": True}],
                "budgetingMethod": _budgeting(cfg.budgeting),
                "objectives": [_objective(cfg.objective, cfg.budgeting, "availability")],
            },
        },
    ]
    if cfg.latency:
        lat = cfg.latency
        sel = f'reporter="destination",destination_service="{cfg.service}",route="{lat.route}"'
        docs.append(
            {
                "apiVersion": "openslo/v1",
                "kind": "SLO",
                "metadata": {
                    "name": f"{cfg.service}-latency",
                    "displayName": f"{lat.route} under {lat.threshold_ms} ms",
                },
                "spec": {
                    "service": cfg.service,
                    "indicator": {
                        "metadata": {"name": f"{cfg.service}-fast-requests"},
                        "spec": {
                            "ratioMetric": {
                                "counter": True,
                                "good": {
                                    "metricSource": {
                                        "type": "Prometheus",
                                        "spec": {"query": _bucket_rate(sel, str(lat.threshold_ms))},
                                    }
                                },
                                "total": {
                                    "metricSource": {
                                        "type": "Prometheus",
                                        "spec": {"query": f'sum(rate({_BUCKET}{{{sel},le="+Inf"}}[1m]))'},
                                    }
                                },
                            }
                        },
                    },
                    "timeWindow": [{"duration": window, "isRolling": True}],
                    "budgetingMethod": _budgeting(lat.budgeting),
                    "objectives": [
                        _objective(
                            lat.objective, lat.budgeting, "latency", good_share=1 - lat.bad_minute_share
                        )
                    ],
                },
            }
        )
    return docs


def _objective(target: float, method: str, name: str, good_share: float | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"displayName": name, "target": target}
    if method == "timeslices":
        out |= {"timeSliceWindow": "1m", "timeSliceTarget": good_share if good_share is not None else target}
    return out


def prometheus_rules(cfg: SloConfig) -> dict[str, Any]:
    """Recording rules for every ladder window + one multi-window alert per tier (long AND short)."""
    name = _metric_name(cfg.service)
    windows = sorted({t.long for t in cfg.ladder} | {t.short for t in cfg.ladder})
    records = []
    for w in windows:
        span = format_duration(w)
        q = availability_queries(cfg.service, span)
        records.append({"record": f"slo:{name}:error_ratio:rate{span}", "expr": f"{q['bad']} / {q['total']}"})
    allowed = round(1 - cfg.objective, 10)
    alerts = []
    for t in cfg.ladder:
        long_s, short_s = format_duration(t.long), format_duration(t.short)
        alerts.append(
            {
                "alert": f"{cfg.service}-burn-tier-{t.tier}",
                "expr": (
                    f"slo:{name}:error_ratio:rate{long_s} > ({t.factor:g} * {allowed:g})"
                    f" and slo:{name}:error_ratio:rate{short_s} > ({t.factor:g} * {allowed:g})"
                ),
                "labels": {"severity": t.action, "service": cfg.service, "tier": str(t.tier)},
                "annotations": {
                    "summary": f"{cfg.service} burning budget {t.factor:g}x over {long_s} and {short_s}",
                    "objective": str(cfg.objective),
                    "window": f"{cfg.window_days}d",
                    "budgeting_method": cfg.budgeting,
                },
            }
        )
    return {
        "groups": [
            {"name": f"{cfg.service}-slo-recording", "rules": records},
            {"name": f"{cfg.service}-slo-burn-alerts", "rules": alerts},
        ]
    }
