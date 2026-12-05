"""Development commands: `python -m chabagan.entrypoints.cli db-reset` (the `make db-reset` target).

db-reset drops every table, recreates the schema and seeds the reference data the app expects. All runs,
incidents, telemetry and history are deleted. Development only: it refuses unless the URL is local.
"""

from __future__ import annotations

import argparse
import sys
from urllib.parse import urlparse

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres"}


def db_reset(database_url: str) -> str:
    from sqlalchemy import text

    from chabagan.adapters.persistence.sqlalchemy.base import create_all, make_engine, make_session_factory
    from chabagan.adapters.persistence.sqlalchemy.repo_reference import seed_reference_data

    if database_url.startswith("memory://"):
        return "memory:// database: nothing to reset (it starts empty every time)"
    host = urlparse(database_url.replace("+psycopg", "")).hostname or ""
    if host not in LOCAL_HOSTS:
        raise SystemExit(f"db-reset refuses a non-local database host {host!r} (development only)")
    engine = make_engine(database_url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    create_all(engine)
    with make_session_factory(engine)() as session:
        seed_reference_data(session)
        session.commit()
    engine.dispose()
    return f"reset {host}: schema recreated and reference data seeded"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="chabagan.entrypoints.cli")
    parser.add_argument("command", choices=["db-reset"])
    args = parser.parse_args(argv)
    if args.command == "db-reset":
        from chabagan.adapters.config.settings import Settings

        print(db_reset(str(Settings().database_url)))


if __name__ == "__main__":
    main(sys.argv[1:])
