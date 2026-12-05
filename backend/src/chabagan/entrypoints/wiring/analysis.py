"""Yeaser's registrations in the composition root (analysis side: config, telemetry, runs, clock, SLO engine).

Names other owners may `get()` (never register them again):
  settings, slo_config, db_engine (SQL mode only), telemetry_store, metrics_query, log_query, trace_query,
  change_query, run_repository, platform_context, clock, fixtures, replay, tail, world_state_fallback,
  config_versions, slo_config_source, request_evaluator, counter_evaluator, indicator_evaluator, snapshots,
  indicators, detections, detector,
  dashboard_data, attributions, attribute_cause, evidence_reader, impacts, assess_impact.
Optional names this module reads if another owner registers them: world_state, incident_command, event_store.

`DATABASE_URL=memory://` runs everything in one process without PostgreSQL (tests, laptop demos).
"""

from __future__ import annotations

import logging
import threading
from functools import lru_cache
from typing import Any

from chabagan.adapters.clock.clocks import ReplayClock
from chabagan.adapters.config.yaml_loader import load_slo_config, load_yaml, parse_slo_config
from chabagan.adapters.persistence.memory.analysis import (
    InMemoryAttributions,
    InMemoryConfigVersions,
    InMemoryDetections,
    InMemoryImpacts,
    InMemorySnapshots,
    LocalIncidentSink,
    RecordingPublisher,
)
from chabagan.adapters.persistence.memory.telemetry import InMemoryTelemetryStore
from chabagan.adapters.telemetry.fixture.catalogue import FixtureCatalogue
from chabagan.adapters.telemetry.fixture.datasets import Datasets
from chabagan.adapters.world.tail_generator import InMemoryWorld, TailGenerator
from chabagan.application.usecases.analysis.attribute import AttributeCause
from chabagan.application.usecases.analysis.context import StoredPlatformContext
from chabagan.application.usecases.analysis.dashboard import dashboard_data
from chabagan.application.usecases.analysis.detect import Detector, IndicatorService
from chabagan.application.usecases.analysis.evidence import EvidenceReader
from chabagan.application.usecases.analysis.impact import AssessImpact
from chabagan.application.usecases.analysis.observe import RequestPathEvaluator
from chabagan.application.usecases.analysis.observe_counters import CounterPathEvaluator, PathByRunEvaluator
from chabagan.application.usecases.analysis.replay import ReplayScenario
from chabagan.application.usecases.analysis.slo_config import VersionedSloConfig
from chabagan.application.usecases.analysis.tail import ExtendTail
from chabagan.application.usecases.learn.calibration import Calibration
from chabagan.application.usecases.learn.corrections import Corrections

MEMORY_URL = "memory://"
log = logging.getLogger(__name__)


def _store(c: Any) -> Any:
    settings = c.get("settings")
    if str(settings.database_url).startswith(MEMORY_URL):
        return InMemoryTelemetryStore()
    from chabagan.adapters.persistence.sqlalchemy.repo_telemetry import SqlTelemetryStore

    return SqlTelemetryStore(c.get("db_engine"))


CONNECT_TIMEOUT_S = 5  # an unreachable PostgreSQL fails fast instead of hanging a request


def _engine(c: Any) -> Any:
    from sqlalchemy import create_engine

    from chabagan.adapters.persistence.sqlalchemy.base import create_all

    url = str(c.get("settings").database_url)
    args = {"connect_timeout": CONNECT_TIMEOUT_S} if url.startswith("postgresql") else {}
    engine = create_engine(url, pool_pre_ping=True, connect_args=args)
    create_all(engine)
    return engine


def _dashboard(c: Any) -> Any:
    """Zero-argument tile provider for /dashboard/summary. Database down -> no tiles (never invented)."""
    from sqlalchemy.exc import SQLAlchemyError

    def tiles() -> list[dict[str, Any]]:
        try:
            return dashboard_data(c.get("run_repository"), c.get("snapshots"), c.get("slo_config_source"))
        except SQLAlchemyError as err:
            log.warning("dashboard_data: database unavailable, no service tiles (%s)", type(err).__name__)
            return []

    return tiles


def _memory(c: Any) -> bool:
    return str(c.get("settings").database_url).startswith(MEMORY_URL)


def _sql(cls_name: str) -> Any:
    def factory(c: Any) -> Any:
        from chabagan.adapters.persistence.sqlalchemy import repo_analysis

        return getattr(repo_analysis, cls_name)(c.get("db_engine"))

    return factory


def _optional_or_none(c: Any, name: str) -> Any:
    try:
        return c.get(name)
    except KeyError:
        return None


def _optional(c: Any, name: str, fallback: str) -> Any:
    try:
        return c.get(name)
    except KeyError:
        return c.get(fallback)


class _EventStorePublisher:
    """Adapts Ragib's EventStore (append to a stream) to the analysis EventPublisher port."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def publish(self, event: Any) -> None:
        stream = "CONFIG-slo" if str(event.event_type) == "config_changed" else event.record_id
        self.store.append(stream, [event], None)


def _publisher(c: Any) -> Any:
    try:
        return _EventStorePublisher(c.get("event_store"))
    except KeyError:
        return c.get("event_publisher_fallback")


def _value_rules(c: Any) -> dict[str, Any]:
    """The same value rules Ragib's value_sanity guard uses (config/safety.yaml), when registered."""
    try:
        return dict(c.get("safety_config").value_rules)
    except KeyError:
        return {}


def world(c: Any) -> Any:
    """Ragib's `world_state` once R4 registers it; the in-memory stand-in until then."""
    return _optional(c, "world_state", "world_state_fallback")


def _correction_store(c: Any) -> Any:
    if _memory(c):
        from chabagan.adapters.persistence.memory.learn import InMemoryCorrections

        return InMemoryCorrections()
    from chabagan.adapters.persistence.sqlalchemy.repo_learn import SqlCorrections

    return SqlCorrections(c.get("db_engine"))


def _labels(c: Any) -> Any:
    """Our labels file (Appendix A as data), read on every request so an edit needs no restart."""
    import json

    from chabagan.domain.learn.calibration import labels_from

    path = c.get("settings").labels_path

    def load() -> dict[str, Any]:
        if not path.exists():
            return {}
        return labels_from(json.loads(path.read_text(encoding="utf-8")))

    return load


def _feedback(c: Any) -> Any:
    """The operator's confirm / correct decisions from the incident history (Ragib's IncidentService)."""

    def history(incident_id: str) -> list[tuple[str, dict[str, Any]]]:
        try:
            events = c.get("incident_service").history(incident_id)
        except KeyError:
            return []
        return [(getattr(e.event_type, "value", str(e.event_type)), dict(e.payload or {})) for e in events]

    return history


def _wall_now() -> Any:
    from datetime import UTC, datetime

    return datetime.now(UTC)


def register(container: Any, settings: Any) -> None:
    container.provide("settings", lambda c: settings)
    container.provide("slo_config", lambda c: load_slo_config(c.get("settings").config_path))
    container.provide("db_engine", _engine)
    container.provide("telemetry_store", _store)
    for name in ("metrics_query", "log_query", "trace_query"):
        container.provide(name, lambda c: _optional(c, "live_telemetry", "telemetry_store"))
    for name in ("change_query", "run_repository"):
        container.provide(name, lambda c: c.get("telemetry_store"))
    container.provide("platform_context", lambda c: StoredPlatformContext(c.get("run_repository")))
    container.provide("clock", lambda c: ReplayClock(c.get("run_repository")))
    container.provide("fixtures", lambda c: FixtureCatalogue(c.get("settings").fixtures_path))
    container.provide(
        "datasets",
        lambda c: Datasets(
            c.get("fixtures"), c.get("settings").datasets_path, c.get("settings").fixtures_kit_path
        ),
    )
    container.provide("world_state_fallback", lambda c: InMemoryWorld())
    container.provide(
        "replay",
        lambda c: ReplayScenario(
            c.get("datasets"), c.get("telemetry_store"), c.get("run_repository"), c.get("clock"), world(c)
        ),
    )
    container.provide(
        "config_versions",
        lambda c: InMemoryConfigVersions() if _memory(c) else _sql("SqlConfigVersions")(c),
    )
    container.provide("snapshots", lambda c: InMemorySnapshots() if _memory(c) else _sql("SqlSnapshots")(c))
    container.provide(
        "detections", lambda c: InMemoryDetections() if _memory(c) else _sql("SqlDetections")(c)
    )
    container.provide("event_publisher_fallback", lambda c: RecordingPublisher())
    container.provide("incident_sink_fallback", lambda c: LocalIncidentSink())
    container.provide(
        "slo_config_source",
        lambda c: VersionedSloConfig(
            c.get("config_versions"),
            parse_slo_config,
            lambda: load_yaml(c.get("settings").config_path / "slo.yaml"),
            c.get("clock"),
            _publisher(c),
        ),
    )
    container.provide(
        "request_evaluator",
        lambda c: RequestPathEvaluator(
            c.get("metrics_query"),
            c.get("run_repository"),
            c.get("clock"),
            c.get("slo_config_source"),
            request_path_down=bool(getattr(c.get("settings"), "fault_request_path_down", False)),
            events=_publisher(c),
        ),
    )
    container.provide(
        "counter_evaluator",
        lambda c: CounterPathEvaluator(
            c.get("metrics_query"), c.get("run_repository"), c.get("clock"), c.get("slo_config_source")
        ),
    )
    container.provide(  # requests path for Part I replays, counters path for advanced runs
        "indicator_evaluator",
        lambda c: PathByRunEvaluator(
            c.get("request_evaluator"), c.get("counter_evaluator"), c.get("run_repository")
        ),
    )
    container.provide(
        "indicators",
        lambda c: IndicatorService(
            c.get("indicator_evaluator"),
            c.get("snapshots"),
            c.get("run_repository"),
            c.get("slo_config_source"),
        ),
    )
    container.provide(
        "detector",
        lambda c: Detector(
            c.get("indicators"),
            c.get("detections"),
            _optional(c, "incident_command", "incident_sink_fallback"),
            c.get("run_repository"),
            c.get("metrics_query"),
            c.get("platform_context"),
            c.get("slo_config_source"),
            subjects=c.get("counter_evaluator").subjects,
        ),
    )
    container.provide("dashboard_data", _dashboard)
    container.provide(
        "attributions", lambda c: InMemoryAttributions() if _memory(c) else _sql("SqlAttributions")(c)
    )
    container.provide(
        "attribute_cause",
        lambda c: AttributeCause(
            c.get("metrics_query"),
            c.get("log_query"),
            c.get("trace_query"),
            c.get("change_query"),
            c.get("run_repository"),
            c.get("platform_context"),
            c.get("clock"),
            c.get("guarded_reasoning"),
            _optional(c, "incident_command", "incident_sink_fallback"),
            c.get("attributions"),
            value_rules=_value_rules(c),
            detections=c.get("detections"),
            max_queries=lambda: c.get("slo_config_source").current()[1].max_queries_per_cycle,
            telemetry=_optional_or_none(c, "self_telemetry"),
            corrections=c.get("correction_store"),
        ),
    )
    container.provide(
        "evidence_reader",
        lambda c: EvidenceReader(
            c.get("metrics_query"),
            c.get("log_query"),
            c.get("trace_query"),
            c.get("change_query"),
            c.get("run_repository"),
            c.get("attributions"),
        ),
    )
    container.provide("correction_store", _correction_store)
    container.provide(
        "corrections", lambda c: Corrections(c.get("correction_store"), c.get("attributions"), _wall_now)
    )
    container.provide(
        "calibration",
        lambda c: Calibration(
            c.get("attributions"), c.get("run_repository"), c.get("evidence_reader"), _labels(c), _feedback(c)
        ),
    )
    container.provide("impacts", lambda c: InMemoryImpacts() if _memory(c) else _sql("SqlImpacts")(c))
    container.provide(
        "assess_impact",
        lambda c: AssessImpact(
            c.get("metrics_query"),
            c.get("run_repository"),
            c.get("platform_context"),
            c.get("snapshots"),
            c.get("detections"),
            c.get("attributions"),
            _optional(c, "incident_command", "incident_sink_fallback"),
            c.get("impacts"),
            c.get("slo_config_source"),
        ),
    )
    container.provide(
        "tail",
        lambda c: ExtendTail(TailGenerator(), c.get("telemetry_store"), c.get("run_repository"), world(c)),
    )


_default_lock = threading.Lock()


def default_container() -> Any:
    """The process-wide container for routers and worker loops (tests override `container_dep`).

    lru_cache alone is not thread-safe on the first call: loop threads starting together would each build
    a container. The lock makes the first build happen once.
    """
    with _default_lock:
        return _build_default()


@lru_cache(maxsize=1)
def _build_default() -> Any:
    from chabagan.adapters.config.settings import Settings
    from chabagan.entrypoints.wiring import build

    return build(Settings())


def container_dep() -> Any:
    """FastAPI dependency: `Depends(container_dep)`; tests use `app.dependency_overrides[container_dep]`."""
    return default_container()
