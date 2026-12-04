"""Ragib's registrations in the composition root (decision side: persistence, incidents)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from chabagan.adapters.persistence.memory.uow import InMemoryUnitOfWork
from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.incidents import IncidentService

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


def register(container: Any, settings: Any) -> None:
    container.provide("decision_clock", lambda c: WallClock())
    container.provide("uow_factory", lambda c: _uow_factory(settings))
    container.provide(
        "incident_service", lambda c: IncidentService(c.get("uow_factory"), c.get("decision_clock"))
    )
