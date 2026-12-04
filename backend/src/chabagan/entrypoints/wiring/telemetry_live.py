"""Live telemetry composition (A9). Owner: Ariful.

`config/platform.yaml → telemetry.mode`:
  fixture  — nothing registered here; analysis reads the fixture store (default)
  live     — Prometheus / Loki / Tempo only (no backup)
  failover — live preferred, fixture store as automatic backup (14C-1)

Registers `live_telemetry` (the FailoverTelemetry) and `telemetry_status`. Yeaser's analysis wiring reads
`live_telemetry` for metrics_query / log_query / trace_query when it is registered.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger("telemetry")

DEFAULTS = {
    "prometheus": "http://localhost:9090",
    "loki": "http://localhost:3100",
    "tempo": "http://localhost:3200",
}


def telemetry_config(settings: Any) -> dict[str, Any]:
    path = Path(getattr(settings, "config_path", "config")) / "platform.yaml"
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except OSError:
        doc = {}
    return dict(doc.get("telemetry") or {})


class _NoBackup:
    """`live` mode: there is no fixture backup, so a failing live call stops the analysis."""

    def __getattr__(self, name: str) -> Any:
        def fail(*_a: Any, **_k: Any) -> Any:
            raise RuntimeError("no backup path in telemetry.mode = live")

        return fail


def _event_reporter(c: Any) -> Any:
    """Record each switch as a `telemetry_failover` event in the event store (stream TELEMETRY)."""

    def report(frm: str, to: str, reason: str) -> None:
        from chabagan.domain.shared.events import DomainEvent, EventType

        event = DomainEvent(
            event_type=EventType.TELEMETRY_FAILOVER,
            at=datetime.now(UTC),
            actor="telemetry",
            role="system",
            record_id="TELEMETRY",
            note=f"{frm} -> {to}: {reason}",
            before={"path": frm},
            after={"path": to},
        )
        try:
            uow_factory = c.get("uow_factory")
        except KeyError:
            log.warning("telemetry_failover not recorded (no event store): %s", event.note)
            return
        with uow_factory() as uow:
            uow.events.append("TELEMETRY", [event], None)

    return report


def _live(c: Any) -> Any:
    from chabagan.adapters.telemetry.live.failover import CircuitBreaker, FailoverTelemetry
    from chabagan.adapters.telemetry.live.http import Backend
    from chabagan.adapters.telemetry.live.limiter import TokenBucket
    from chabagan.adapters.telemetry.live.loki import LokiLogs
    from chabagan.adapters.telemetry.live.prometheus import PrometheusMetrics
    from chabagan.adapters.telemetry.live.tempo import TempoTraces

    cfg = telemetry_config(c.get("settings"))
    urls = {**DEFAULTS, **(cfg.get("live") or {})}
    rate = float(cfg.get("query_rate_per_second", 5))
    timeout = float(cfg.get("timeout_seconds", 5))
    counter = c.get("telemetry_query_counter")

    def backend(name: str) -> Backend:
        return Backend(name, urls[name], TokenBucket(rate), counter, timeout)

    mode = str(cfg.get("mode", "fixture"))
    breaker_cfg = cfg.get("breaker") or {}
    return FailoverTelemetry(
        backup=c.get("telemetry_store") if mode == "failover" else _NoBackup(),
        metrics=PrometheusMetrics(backend("prometheus")),
        logs=LokiLogs(backend("loki")),
        traces=TempoTraces(backend("tempo")),
        breaker=CircuitBreaker(
            int(breaker_cfg.get("failures_to_open", 3)), float(breaker_cfg.get("open_seconds", 30))
        ),
        on_switch=_event_reporter(c),
    )


def _status(c: Any) -> Any:
    cfg = telemetry_config(c.get("settings"))
    mode = str(cfg.get("mode", "fixture"))

    def status() -> dict[str, Any]:
        counter = c.get("telemetry_query_counter")
        base = {
            "mode": mode,
            "query_rate_per_second": float(cfg.get("query_rate_per_second", 5)),
            "queries_total": dict(counter.total),
        }
        if mode == "fixture":
            return {
                **base,
                "path_in_use": "fixture-db",
                "breaker": "n/a",
                "last_failover_at": None,
                "last_error": None,
            }
        return {**base, **c.get("live_telemetry").status()}

    return status


def register(container: Any, settings: Any) -> None:
    from chabagan.adapters.telemetry.live.limiter import QueryCounter

    container.provide("telemetry_query_counter", lambda c: QueryCounter())
    container.provide("telemetry_status", _status)
    mode = str(telemetry_config(settings).get("mode", "fixture"))
    if mode in ("live", "failover"):
        container.provide("live_telemetry", _live)
    elif mode != "fixture":
        log.warning("unknown telemetry.mode %r; using the fixture store", mode)
