"""Ragib's registrations in the composition root (decision side: persistence, incidents)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from chabagan.adapters.persistence.memory.uow import InMemoryUnitOfWork
from chabagan.adapters.persistence.memory.world import InMemoryWorldState
from chabagan.adapters.reasoning.rules import RulesReasoning
from chabagan.adapters.remediation.simulated_cluster import SimulatedCluster
from chabagan.application.agent.guarded_reasoning import GuardedReasoning
from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.actions import ActionExecutor
from chabagan.application.usecases.decision.dispatch import Dispatcher
from chabagan.application.usecases.decision.incidents import IncidentService
from chabagan.application.usecases.decision.plans import AutonomyPolicy, PlanService
from chabagan.domain.safety import SafetyConfig

MEMORY_URL_PREFIX = "memory"


class WallClock:
    """Used until Yeaser's replay clock is registered; same shape as the Clock port."""

    def now(self, run_id: str | None = None) -> datetime:
        return datetime.now(UTC)


def _uow_factory(settings: Any) -> Callable[[], UnitOfWork]:
    if settings.database_url.startswith(MEMORY_URL_PREFIX):
        return InMemoryUnitOfWork.factory()
    from chabagan.adapters.persistence.sqlalchemy.base import create_all, make_engine, make_session_factory
    from chabagan.adapters.persistence.sqlalchemy.repo_reference import seed_reference_data
    from chabagan.adapters.persistence.sqlalchemy.uow import SqlUnitOfWork

    engine = make_engine(settings.database_url)
    create_all(engine)  # idempotent (plan 5.9)
    with make_session_factory(engine)() as session:
        seed_reference_data(session)
        session.commit()
    return SqlUnitOfWork.factory(engine)


def _yaml(settings: Any, name: str) -> dict[str, Any]:
    import yaml

    return yaml.safe_load((settings.config_path / name).read_text()) or {}


def _clock(c: Any) -> Any:
    """Yeaser's scenario clock when it is registered (replays get scenario time), else the wall clock."""
    try:
        return c.get("clock")
    except KeyError:
        return WallClock()


def _world(settings: Any) -> Any:
    if settings.database_url.startswith(MEMORY_URL_PREFIX):
        return InMemoryWorldState()
    from chabagan.adapters.persistence.sqlalchemy.base import create_all, make_engine, make_session_factory
    from chabagan.adapters.persistence.sqlalchemy.repo_world import SqlWorldState

    engine = make_engine(settings.database_url)
    create_all(engine)
    return SqlWorldState(make_session_factory(engine))


def register(container: Any, settings: Any) -> None:
    container.provide("decision_clock", _clock)
    container.provide("uow_factory", lambda c: _uow_factory(settings))
    container.provide(
        "incident_service", lambda c: IncidentService(c.get("uow_factory"), c.get("decision_clock"))
    )
    container.provide("safety_config", lambda c: SafetyConfig.from_mapping(_yaml(settings, "safety.yaml")))
    container.provide("agent_config", lambda c: _yaml(settings, "agent.yaml"))
    container.provide(
        "plan_service",
        lambda c: PlanService(
            c.get("uow_factory"),
            c.get("decision_clock"),
            c.get("safety_config"),
            AutonomyPolicy.from_mapping(c.get("agent_config").get("autonomy", {})),
            approval_timeout_minutes=int(
                c.get("agent_config").get("approvals", {}).get("timeout_minutes", 10)
            ),
        ),
    )
    container.provide(
        "guarded_reasoning",
        lambda c: GuardedReasoning([RulesReasoning()], c.get("agent_config").get("injection_patterns", [])),
    )
    container.provide(
        "action_executor", lambda c: ActionExecutor(c.get("uow_factory"), c.get("decision_clock"))
    )
    # names Yeaser's wiring reads when present (his replay seeds the world; his detector opens incidents)
    container.provide("world_state", lambda c: _world(settings))
    # "incident_command": registered once Yeaser's detector test reads incidents from it, not his stand-in
    container.provide("remediation", lambda c: SimulatedCluster(c.get("world_state")))
    container.provide(
        "dispatcher",
        lambda c: Dispatcher(c.get("uow_factory"), c.get("remediation"), c.get("decision_clock")),
    )
