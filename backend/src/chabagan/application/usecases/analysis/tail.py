"""Tail mode: after window.end, write generated rows up to the scenario clock.

This is how verification can see recovery.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from chabagan.application.ports.telemetry import RunRepository, TelemetryWriter
from chabagan.domain.telemetry.models import MetricSample, RequestObservation
from chabagan.domain.telemetry.run import Run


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
        if run.clock_at <= after:
            return 0
        rows, metrics, cond = self.source.rows(
            run, self.world, after, run.clock_at, (last.seq if last else 0) + 1
        )
        self.store.write_requests(rows)
        self.store.write_metrics(metrics)
        if run.notes.get("world_condition") != cond.mode:
            self.runs.save(
                run.with_(notes={**run.notes, "world_condition": cond.mode, "world_reason": cond.reason})
            )
        return len(rows)
