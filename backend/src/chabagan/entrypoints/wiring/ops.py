"""Composition for platform operations (A8). Owner: Ariful.

Registers: self_telemetry (prom, or otel when OTEL_EXPORTER_OTLP_ENDPOINT is set), request_stats,
ops_repository, ops_service, and the dashboard providers platform_tiles / alert_states.
Without a SQL database (memory:// test runs) the ops providers are simply not usable: every caller
treats them as optional, so nothing is invented.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger("ops")


def _platform_config(settings: Any) -> dict[str, Any]:
    path = Path(getattr(settings, "config_path", "config")) / "platform.yaml"
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except OSError:
        return {}


def _telemetry(c: Any) -> Any:
    from chabagan.adapters.observability.prom import PromTelemetry

    prom = PromTelemetry()
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return prom
    try:
        from chabagan.adapters.observability.otel import OtelTelemetry

        settings = c.get("settings")
        return OtelTelemetry("chabagan", getattr(settings, "instance_id", "local"), endpoint, prom)
    except Exception:  # the Collector is optional: keep Prometheus metrics if OTel cannot start
        log.exception("OpenTelemetry exporter unavailable; using Prometheus only")
        return prom


def _repository(c: Any) -> Any:
    from chabagan.adapters.persistence.sqlalchemy.repo_ops import OpsRepository

    return OpsRepository(c.get("db_engine"))


def _service(c: Any) -> Any:
    from chabagan.adapters.observability.ops_service import OpsConfig, OpsService

    settings = c.get("settings")
    return OpsService(
        c.get("ops_repository"),
        OpsConfig.from_platform(_platform_config(settings)),
        getattr(settings, "instance_id", "local"),
        c.get("request_stats"),
    )


def register(container: Any, settings: Any) -> None:
    from chabagan.adapters.observability.requests import RequestStats

    container.provide("self_telemetry", _telemetry)
    container.provide("request_stats", lambda c: RequestStats())
    container.provide("ops_repository", _repository)
    container.provide("ops_service", _service)
    container.provide("platform_tiles", lambda c: c.get("ops_service").platform_tiles)
    container.provide("alert_states", lambda c: c.get("ops_service").alert_states)
