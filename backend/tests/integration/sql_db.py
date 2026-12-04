"""Shared helper for Ragib's PostgreSQL tests (needs `make db-up`; uses TEST_DATABASE_URL)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from chabagan.adapters.persistence.sqlalchemy.base import create_all, make_engine, make_session_factory

DEFAULT_TEST_URL = "postgresql+psycopg://chabagan:chabagan@localhost:5432/chabagan_test"

# Tables written by these tests; emptied before each test.
RAGIB_TABLES = (
    "history_events",
    "outbox",
    "idempotency_keys",
    "incidents",
    "id_counters",
    "closures",
    "plan_actions",
    "approvals",
    "plans",
    "executions",
    "world_objects",
    "world_applied_keys",
    "demo_users",
    "system_settings",
)

_engine: Engine | None = None


def db_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = make_engine(os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL))
        create_all(_engine)
    return _engine


def clean() -> None:
    with db_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(RAGIB_TABLES)} RESTART IDENTITY CASCADE"))


@contextmanager
def clean_session() -> Iterator[Session]:
    clean()
    session = make_session_factory(db_engine())()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
