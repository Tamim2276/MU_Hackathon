"""Replay ticker: advances each active run's scenario clock by 30 s every `30 / speed` real seconds.

After the fixture window (tail mode) the clock only moves while something needs new telemetry: no
incident yet (for at most IDLE_TAIL), or an incident that is being worked on (detected, attributing,
executing, verifying). While every incident of the run waits for a human or is finished, the clock is
held: no new tail rows are written, and the detector skips the run because its clock did not change.
No tail runs longer than MAX_TAIL. Without this, tail data grows without limit and one detector pass
over old runs takes minutes, so new runs open their incidents late.
"""

from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

from chabagan.domain.telemetry.run import TICK
from chabagan.entrypoints.wiring.analysis import default_container
from chabagan.entrypoints.worker.loop import Loop

_last_tick: dict[str, float] = {}

# Incident statuses in which nothing changes until a human acts (or the incident is finished).
WAITING_STATUSES = frozenset(
    {"ATTRIBUTED", "NEEDS_REVIEW", "PLANNING", "AWAITING_APPROVAL", "RESOLVED", "ESCALATED"}
)
IDLE_TAIL = timedelta(minutes=30)  # scenario time a tail run with no incident keeps going
# Hard ceiling on any tail, whatever its incidents do. An incident stuck in EXECUTING used to keep the
# clock moving for good: one run reached 21 h of tail and 6.5 M request rows, and the worker grew to
# 12 GB loading them. 2 h of scenario time leaves room for about a dozen 10-minute verifications
# (safety.yaml verification.timeout_seconds); the clock is already held while a human decides.
MAX_TAIL = timedelta(hours=2)


def needs_clock(container: Any, run: Any) -> bool:
    """True when the run's clock should advance this tick (always while the fixture replays)."""
    if run.status != "tail":
        return True
    if run.clock_at >= run.window_end + MAX_TAIL:
        return False
    try:
        incidents = container.get("incident_service").list(run_id=run.id)
    except Exception:  # incident store unavailable: keep the old behaviour rather than freeze
        return True
    if not incidents:
        return run.clock_at < run.window_end + IDLE_TAIL
    return any(i.get("status") not in WAITING_STATUSES for i in incidents)


def tick_due_runs(container: Any, now: float | None = None) -> list[str]:
    """Tick every run whose real-time interval has passed; returns the run ids ticked."""
    now = time.monotonic() if now is None else now
    ticked: list[str] = []
    replay = container.get("replay")
    for run in container.get("run_repository").list():
        if not run.active:
            _last_tick.pop(run.id, None)
            continue
        if not needs_clock(container, run):
            continue  # held: waiting for a human or finished
        interval = TICK.total_seconds() / max(run.speed, 1e-6)
        last = _last_tick.setdefault(run.id, now)
        if now - last >= interval:
            replay.tick(run.id)
            _last_tick[run.id] = now
            ticked.append(run.id)
    return ticked


LOOP = Loop(name="replay_ticker", every_seconds=0.5, run=lambda: tick_due_runs(default_container()))
