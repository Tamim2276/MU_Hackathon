"""Replay ticker: advances each active run's scenario clock by 30 s every `30 / speed` real seconds."""

from __future__ import annotations

import time
from typing import Any

from chabagan.domain.telemetry.run import TICK
from chabagan.entrypoints.wiring.analysis import default_container
from chabagan.entrypoints.worker.loop import Loop

_last_tick: dict[str, float] = {}


def tick_due_runs(container: Any, now: float | None = None) -> list[str]:
    """Tick every run whose real-time interval has passed; returns the run ids ticked."""
    now = time.monotonic() if now is None else now
    ticked: list[str] = []
    replay = container.get("replay")
    for run in container.get("run_repository").list():
        if not run.active:
            _last_tick.pop(run.id, None)
            continue
        interval = TICK.total_seconds() / max(run.speed, 1e-6)
        last = _last_tick.setdefault(run.id, now)
        if now - last >= interval:
            replay.tick(run.id)
            _last_tick[run.id] = now
            ticked.append(run.id)
    return ticked


LOOP = Loop(name="replay_ticker", every_seconds=0.5, run=lambda: tick_due_runs(default_container()))
