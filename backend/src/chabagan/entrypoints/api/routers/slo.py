"""SLO configuration: GET /slo, PATCH /slo/{service} (new version + config_changed), GET /config/versions."""

from __future__ import annotations

from typing import Annotated, Any, Literal

import yaml
from fastapi import APIRouter, Header, Query, Response

from chabagan.domain.shared.errors import DomainError, NotFound
from chabagan.domain.shared.time import format_duration
from chabagan.domain.slo.export import openslo, prometheus_rules
from chabagan.entrypoints.api.schemas.analysis_common import ContainerDep, fail, jsonable
from chabagan.entrypoints.api.schemas.slo import SloPatch

router = APIRouter(tags=["slo"])


def slo_view(version: int | None, cfg: Any) -> dict[str, Any]:
    services = {}
    for name, s in cfg.services.items():
        services[name] = {
            "objective": s.objective,
            "allowed_error_rate": round(s.allowed_error_rate, 9),
            "window_days": s.window_days,
            "budgeting_method": s.budgeting,
            "edge_path": s.edge_path,
            "measured_at": s.measured_at,
            "long_window_assumption": s.long_window_assumption,
            "min_events_short": s.min_events_short,
            "min_events_long": s.min_events_long,
            "latency": jsonable(s.latency),
            "exclusions": [
                {"id": r.id, "enabled": r.enabled, "match": r.match, "description": r.describe()}
                for r in s.exclusions
            ],
            "ladder": [
                {
                    "tier": t.tier,
                    "long": format_duration(t.long),
                    "short": format_duration(t.short),
                    "factor": t.factor,
                    "action": t.action,
                    "page_threshold_error_rate": round(t.factor * s.allowed_error_rate, 9),
                    "label": t.label(),
                }
                for t in s.ladder
            ],
        }
    return {
        "version": version,
        "reading": cfg.reading,
        "requests_per_second": cfg.requests_per_second,
        "services": services,
    }


@router.get("/slo")
def get_slo(c: ContainerDep) -> dict[str, Any]:
    version, cfg = c.get("slo_config_source").current()
    return slo_view(version, cfg)


@router.patch("/slo/{service}")
def patch_slo(
    service: str,
    body: SloPatch,
    c: ContainerDep,
    x_actor: Annotated[str | None, Header()] = None,
    x_role: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    source = c.get("slo_config_source")
    try:
        v = source.change(service, body.changes(), x_actor or "anonymous", x_role or "unknown", body.reason)
    except DomainError as err:
        fail(err)
    version, cfg = source.current()
    return {"version": v.id, "changed_by": v.actor, "reason": v.reason, "slo": slo_view(version, cfg)}


@router.get("/slo/{service}/export")
def export_slo(
    service: str,
    c: ContainerDep,
    format: Annotated[Literal["openslo", "prometheus"], Query()] = "openslo",  # noqa: A002 - API field name
) -> Response:
    """OpenSLO v1 documents or Prometheus recording + multi-window burn alert rules, as YAML (R8)."""
    _, cfgset = c.get("slo_config_source").current()
    if service not in cfgset.services:
        fail(NotFound("service", service))
    cfg = cfgset.for_service(service)
    if format == "openslo":
        text = yaml.safe_dump_all(openslo(cfg), sort_keys=False)
    else:
        text = yaml.safe_dump(prometheus_rules(cfg), sort_keys=False)
    return Response(text, media_type="application/yaml")


@router.get("/config/versions")
def config_versions(c: ContainerDep, kind: Annotated[str | None, Query()] = None) -> list[dict[str, Any]]:
    return [jsonable(v) for v in c.get("config_versions").list(kind)]
