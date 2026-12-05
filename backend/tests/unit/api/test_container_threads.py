"""Worker loops start together in threads: each name in the container must be built once, never twice."""

from __future__ import annotations

import threading
import time

from chabagan.entrypoints.wiring import Container
from chabagan.entrypoints.worker.main import preload


def test_parallel_first_gets_build_each_name_once() -> None:
    c = Container()
    built = {"store": 0, "service": 0}

    def store(_: Container) -> object:
        built["store"] += 1
        time.sleep(0.05)  # slow factory: without a lock every waiting thread would build its own
        return object()

    def service(c: Container) -> object:
        built["service"] += 1
        return (c.get("store"),)  # a factory resolving its own dependency (reentrant)

    c.provide("store", store)
    c.provide("service", service)
    start = threading.Barrier(12)
    seen: list[object] = []

    def worker() -> None:
        start.wait()
        seen.append(c.get("service"))

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert built == {"store": 1, "service": 1}
    assert len({id(s) for s in seen}) == 1


def test_worker_preloads_the_sql_table_modules_before_loops_start() -> None:
    import sys

    preload()
    assert "chabagan.adapters.persistence.sqlalchemy.models.analysis" in sys.modules


def test_the_api_preloads_the_sql_table_modules_too() -> None:
    """The API's request threads and its metrics flush thread raced on the same import."""
    import inspect

    from chabagan.entrypoints.api import app

    assert "wiring.preload()" in inspect.getsource(app.create_app)
