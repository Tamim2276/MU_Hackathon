"""Runs (one replay of one scenario) and the parsed fixture bundle the Collect stage produces."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from chabagan.domain.telemetry.models import (
    ChangeEvent,
    CounterSeries,
    LogLine,
    MetricSample,
    RequestObservation,
    Span,
)

RUN_KINDS = ("part1", "corrected", "advanced", "variant", "agentic")
RUN_STATUSES = ("ingesting", "replaying", "tail", "analysed", "stopped", "failed")
TICK = timedelta(seconds=30)  # scenario time per replay tick (BUILD_PLAN 4.7)


@dataclass(frozen=True)
class Run:
    id: str
    scenario: str
    kind: str
    reading: str
    fixture_path: str
    seed: int | None
    status: str
    window_start: datetime
    window_end: datetime
    clock_at: datetime
    speed: float
    created_by: str
    created_at: datetime
    notes: dict[str, Any] = field(default_factory=dict)

    @property
    def active(self) -> bool:
        return self.status in ("replaying", "tail")

    def with_(self, **changes: Any) -> Run:
        return replace(self, **changes)


@dataclass(frozen=True)
class FixtureBundle:
    """Everything one fixture file holds, already converted to domain objects (run_id filled later)."""

    scenario: str
    title: str
    kind: str
    reading: str
    path: str
    window_start: datetime
    window_end: datetime
    requests_per_second: float | None
    context: dict[str, Any]
    requests: list[RequestObservation] = field(default_factory=list)
    metrics: list[MetricSample] = field(default_factory=list)
    counters: list[CounterSeries] = field(default_factory=list)
    logs: list[LogLine] = field(default_factory=list)
    spans: list[Span] = field(default_factory=list)
    changes: list[ChangeEvent] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    unknown_services: list[str] = field(default_factory=list)
    seed: int | None = None

    def counts(self) -> dict[str, int]:
        return {
            "request_observations": len(self.requests),
            "metric_series": len(self.metrics),
            "counter_series": len(self.counters),
            "log_lines": len(self.logs),
            "trace_spans": len(self.spans),
            "change_events": len(self.changes),
        }

    def for_run(self, run_id: str) -> FixtureBundle:
        """Copy with every record stamped with the run id."""
        return replace(
            self,
            requests=[replace(r, run_id=run_id) for r in self.requests],
            metrics=[replace(m, run_id=run_id) for m in self.metrics],
            counters=[replace(c, run_id=run_id) for c in self.counters],
            logs=[replace(x, run_id=run_id) for x in self.logs],
            spans=[replace(s, run_id=run_id) for s in self.spans],
            changes=[replace(c, run_id=run_id) for c in self.changes],
        )


def world_seed(changes: list[ChangeEvent]) -> list[tuple[str, str, str]]:
    """(target, field, value) for the *current* value of every changed field: the latest change wins."""
    latest: dict[tuple[str, str], ChangeEvent] = {}
    for ch in sorted(changes, key=lambda c: c.at):
        if ch.target and ch.field and ch.current is not None:
            latest[(ch.target, ch.field)] = ch
    return [(t, f, c.current) for (t, f), c in latest.items() if c.current is not None]
