"""Worker process: runs every LOOP found in entrypoints/worker/loops/.

Team members add loop files; they never edit this file.
"""

from __future__ import annotations

import argparse
import importlib
import logging
import os
import pkgutil
import threading
import time

from chabagan.entrypoints.worker import loops as loops_pkg
from chabagan.entrypoints.worker.loop import Loop

log = logging.getLogger("worker")


def discover(only: set[str]) -> list[Loop]:
    found: list[Loop] = []
    for info in pkgutil.iter_modules(loops_pkg.__path__):
        module = importlib.import_module(f"{loops_pkg.__name__}.{info.name}")
        loop = getattr(module, "LOOP", None)
        if isinstance(loop, Loop) and (not only or loop.name in only):
            found.append(loop)
    return found


def _run_forever(loop: Loop, stop: threading.Event) -> None:
    while not stop.is_set():
        started = time.monotonic()
        try:
            loop.run()
        except Exception:  # one failing loop must never kill the worker
            log.exception("loop %s failed", loop.name)
        stop.wait(max(0.0, loop.every_seconds - (time.monotonic() - started)))


def preload() -> None:
    """Import the SQL table modules once, before any loop thread starts.

    The models package imports every table module; doing that from several threads at once can trip
    Python's import lock ("_DeadlockError ... models.analysis"). One import here makes later ones no-ops.
    """
    importlib.import_module("chabagan.adapters.persistence.sqlalchemy.models")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*", default=[], help="run only these loop names")
    parser.add_argument("--topics", nargs="*", default=[], help="outbox topics for the dispatcher loop")
    args = parser.parse_args()
    if args.topics:
        os.environ["DISPATCH_TOPICS"] = ",".join(args.topics)  # read by the dispatcher at run time
    logging.basicConfig(level=logging.INFO)
    preload()
    stop = threading.Event()
    threads = [
        threading.Thread(target=_run_forever, args=(lp, stop), name=lp.name, daemon=True)
        for lp in discover(set(args.only))
    ]
    for t in threads:
        t.start()
    log.info("worker started: %s", [t.name for t in threads])
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        stop.set()
