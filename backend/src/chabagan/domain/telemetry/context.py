"""Turn a fixture's raw `context` block into domain facts (service directory, controllers, mesh)."""

from __future__ import annotations

import re
from typing import Any

from chabagan.domain.shared.time import parse_duration
from chabagan.domain.telemetry.models import ControllerInfo, MeshInfo, ServiceInfo, SyncWindow


def _bool(v: Any) -> bool:
    return v if isinstance(v, bool) else str(v).strip().lower() in ("true", "1", "yes")


def services(ctx: dict[str, Any]) -> list[ServiceInfo]:
    return [
        ServiceInfo(id=str(s["id"]), owner=s.get("owner"), edge_path=_bool(s.get("edge_path", False)))
        for s in ctx.get("services", [])
    ]


def edge_path(ctx: dict[str, Any]) -> list[str]:
    """Flattened edge path; nested lists (parallel callees) are expanded in order."""
    out: list[str] = []

    def walk(item: Any) -> None:
        if isinstance(item, list):
            for x in item:
                walk(x)
        elif item is not None:
            out.append(str(item))

    walk(ctx.get("edge_path", []))
    if not out:
        out = [s.id for s in services(ctx) if s.edge_path]
    return out


def _seconds(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, int | float):
        return int(value)
    return int(parse_duration(str(value)).total_seconds())


def controllers(ctx: dict[str, Any]) -> list[ControllerInfo]:
    windows = [
        (
            str(w.get("controller", "")),
            SyncWindow(
                kind=str(w.get("kind", "deny")),
                schedule=str(w.get("schedule", "")),
                duration=str(w.get("duration", "")),
                applications=[str(a) for a in w.get("applications", [])],
                manual_sync=_bool(w.get("manual_sync", False)),
                timezone=w.get("timezone"),
                active_at_end=w.get("active_at_end"),
            ),
        )
        for w in ctx.get("sync_windows", [])
    ]
    out: list[ControllerInfo] = []
    for c in ctx.get("controllers", []):
        name = str(c.get("name", ""))
        kind = "flux" if name == "flux" or c.get("kind") == "Kustomization" else "argocd"
        out.append(
            ControllerInfo(
                name=name,
                kind=kind,
                app=c.get("app"),
                path=c.get("path"),
                auto_sync=_bool(c.get("auto_sync", kind == "flux")),
                self_heal=_bool(c.get("self_heal", kind == "flux")),
                revert_within_seconds=_seconds(c.get("revert_within_seconds")),
                interval_seconds=_seconds(c.get("interval") or c.get("interval_seconds")),
                backoff_seconds=[
                    int(x) for x in c.get("self_heal_backoff_seconds", c.get("backoff_seconds", []))
                ],
                sync_windows=[w for owner, w in windows if owner in ("", name)],
            )
        )
    return out


def mesh(ctx: dict[str, Any]) -> MeshInfo:
    matcher = ctx.get("proxy_stats_matcher") or {}
    return MeshInfo(
        mode=str(ctx.get("mesh_mode", "sidecar")),
        protocol=ctx.get("protocol"),
        waypoints=list(ctx.get("waypoints", [])),
        stats_matcher=list(matcher.get("inclusionRegexps", [])) if isinstance(matcher, dict) else [],
        pods={str(k): list(v) for k, v in (ctx.get("pods") or {}).items()},
        canary_routes=list(ctx.get("active_canary_routes", [])),
        retry_policy=ctx.get("retry_policy"),
    )


def emergency_pattern(ctx: dict[str, Any], default: str = "^EMERGENCY-") -> str:
    return str(ctx.get("declared_emergency_pattern") or ctx.get("emergency_pattern") or default)


def stat_exported(ctx: dict[str, Any], metric_name: str) -> bool:
    """Whether the proxy stats matcher exports this Envoy stat (missing ≠ zero; it is a gap)."""
    patterns = mesh(ctx).stats_matcher
    if not patterns:
        return True
    return any(re.fullmatch(p, metric_name) or re.search(p, metric_name) for p in patterns)
