"""Applies queued executions (outbox topic `execute`). DISPATCH_TOPICS limits the topics this worker takes."""

from __future__ import annotations

import os
import socket

from chabagan.entrypoints import wiring
from chabagan.entrypoints.worker.loop import Loop


def run() -> None:
    raw = os.environ.get("DISPATCH_TOPICS", "")
    topics = frozenset(t for t in raw.split(",") if t) or None
    wiring.shared().get("dispatcher").run_once(
        worker_id=f"{socket.gethostname()}:{os.getpid()}", topics=topics
    )


LOOP = Loop(name="dispatcher", every_seconds=2, run=run)
