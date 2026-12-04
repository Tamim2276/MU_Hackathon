"""Shared fixture for the remediation tests: a unit of work and a simulated world, memory and SQL."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

from chabagan.adapters.persistence.memory.uow import InMemoryUnitOfWork
from chabagan.adapters.persistence.memory.world import InMemoryWorldState
from chabagan.application.ports.uow import UnitOfWork


@pytest.fixture(params=["memory", pytest.param("sql", marks=pytest.mark.integration)])
def env(request) -> Iterator[tuple[Callable[[], UnitOfWork], object]]:
    if request.param == "memory":
        yield InMemoryUnitOfWork.factory(), InMemoryWorldState()
        return
    from chabagan.adapters.persistence.sqlalchemy.base import make_session_factory
    from chabagan.adapters.persistence.sqlalchemy.repo_world import SqlWorldState
    from chabagan.adapters.persistence.sqlalchemy.uow import SqlUnitOfWork
    from tests.integration.sql_db import clean, db_engine

    clean()
    yield SqlUnitOfWork.factory(db_engine()), SqlWorldState(make_session_factory(db_engine()))


@pytest.fixture(params=["memory", pytest.param("sql", marks=pytest.mark.integration)])
def uow_factory(request) -> Iterator[Callable[[], UnitOfWork]]:
    if request.param == "memory":
        yield InMemoryUnitOfWork.factory()
        return
    from chabagan.adapters.persistence.sqlalchemy.uow import SqlUnitOfWork
    from tests.integration.sql_db import clean, db_engine

    clean()
    yield SqlUnitOfWork.factory(db_engine())
