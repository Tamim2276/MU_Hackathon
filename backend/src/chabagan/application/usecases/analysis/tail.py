"""Tail mode: after window.end, write generated rows up to the scenario clock.

This is how verification can see recovery.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Protocol

from chabagan.application.ports.telemetry import RunRepository, TelemetryWriter
from chabagan.domain.telemetry.models import MetricSample, RequestObservation
from chabagan.domain.telemetry.run import Run

# Scenario time written per call. A tail that fell behind (the worker was down, or ran out of memory) used
# to generate the whole gap at once: 12 h of a busy service is millions of rows in memory in one step.
# Slices keep each step small; the loop runs every second, so a gap still closes quickly.
SLICE = timedelta(minutes=10)


class RowSource(Protocol):
    def rows(
        self, run: Run, world: Any, after: datetime, until: datetime, first_seq: int
    ) -> tuple[list[RequestObservation], list[MetricSample], Any]: ...


class ExtendTail:
    def __init__(self, source: RowSource, store: TelemetryWriter, runs: RunRepository, world: Any) -> None:
        self.source = source
        self.store = store
        self.runs = runs
        self.world = world

    def run_once(self, run_id: str) -> int:
        """Rows written this call (0 when nothing is due). Idempotent: resumes after the last stored row."""
        run = self.runs.get(run_id)
        if run is None or run.status != "tail":
            return 0
        last = self.store.last_request(run_id)
        after = max(last.ts, run.window_end) if last else run.window_end
        first_seq = (last.seq if last else 0) + 1
        while after < run.clock_at:
            until = min(run.clock_at, after + SLICE)
            rows, metrics, cond = self.source.rows(run, self.world, after, until, first_seq)
            self.store.write_requests(rows)
            self.store.write_metrics(metrics)
            if run.notes.get("world_condition") != cond.mode:
                run = run.with_(
                    notes={**run.notes, "world_condition": cond.mode, "world_reason": cond.reason}
                )
                self.runs.save(run)
            if rows:
                return len(rows)  # one slice per call; the next call resumes after the last stored row
            after = until  # a quiet slice: move on rather than stall on it
        return 0
