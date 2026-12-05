"""`make db-reset` (python -m chabagan.entrypoints.cli db-reset): development only."""

from __future__ import annotations

import pytest

from chabagan.entrypoints.cli import db_reset


def test_db_reset_refuses_a_database_that_is_not_local() -> None:
    with pytest.raises(SystemExit, match="non-local"):
        db_reset("postgresql+psycopg://u:p@db.example.com:5432/prod")


def test_db_reset_on_memory_has_nothing_to_do() -> None:
    assert "nothing to reset" in db_reset("memory://")
