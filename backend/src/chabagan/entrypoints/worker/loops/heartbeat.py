"""Worker heartbeat every 10 s — the dead-man's switch reads it (A8, 14B-2)."""

from __future__ import annotations

import os
import socket
from datetime import UTC, datetime

from chabagan.entrypoints import wiring
from chabagan.entrypoints.worker.loop import Loop

INSTANCE = os.environ.get("INSTANCE_ID") or socket.gethostname()


def run() -> None:
    wiring.shared().get("ops_repository").beat("worker", INSTANCE, datetime.now(UTC), {"pid": os.getpid()})


LOOP = Loop(name="heartbeat", every_seconds=10, run=run)
