"""PostgreSQL UnitOfWork: events, outbox, idempotency and projection in one transaction."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from chabagan.adapters.persistence.sqlalchemy.base import make_session_factory
from chabagan.adapters.persistence.sqlalchemy.repo_events import SqlEventStore
from chabagan.adapters.persistence.sqlalchemy.repo_executions import SqlExecutionStore
from chabagan.adapters.persistence.sqlalchemy.repo_idempotency import SqlIdempotencyStore
from chabagan.adapters.persistence.sqlalchemy.repo_incidents import IncidentProjection, SqlIdAllocator
from chabagan.adapters.persistence.sqlalchemy.repo_outbox import SqlOutbox
from chabagan.adapters.persistence.sqlalchemy.repo_plans import SqlPlanStore
from chabagan.application.ports.events import StoreUnavailable


def _utc_now() -> datetime:
    return datetime.now(UTC)


class SqlUnitOfWork:
    events: SqlEventStore
    outbox: SqlOutbox
    idempotency: SqlIdempotencyStore
    projection: IncidentProjection
    ids: SqlIdAllocator
    plans: SqlPlanStore
    executions: SqlExecutionStore
    session: Session

    def __init__(self, session_factory: sessionmaker, now: Callable[[], datetime] = _utc_now) -> None:
        self._factory = session_factory
        self._now = now

    @classmethod
    def factory(cls, engine: Engine, now: Callable[[], datetime] = _utc_now) -> Callable[[], SqlUnitOfWork]:
        session_factory = make_session_factory(engine)
        return lambda: cls(session_factory, now)

    def __enter__(self) -> SqlUnitOfWork:
        self.session = self._factory()
        self.events = SqlEventStore(self.session)
        self.outbox = SqlOutbox(self.session, now=self._now)
        self.idempotency = SqlIdempotencyStore(self.session)
        self.projection = IncidentProjection(self.session)
        self.ids = SqlIdAllocator(self.session)
        self.plans = SqlPlanStore(self.session)
        self.executions = SqlExecutionStore(self.session)
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            if exc_type is None:
                self.session.commit()
            else:
                self.session.rollback()
        except DBAPIError as err:
            self.session.rollback()
            raise StoreUnavailable(str(err.orig)) from err
        finally:
            self.session.close()
