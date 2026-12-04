"""Bounded query load (R9, 14C-3): one analysis cycle issues at most `max_queries_per_cycle` queries.

A query past the budget is not sent: it returns an empty, degraded result naming what was skipped, so the
analysis records the gap instead of hammering the backend. The count is kept (and reported as the
`analysis_queries_total` metric when a SelfTelemetry adapter is wired).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, TypeVar

from chabagan.application.ports.telemetry import QueryResult

T = TypeVar("T")


class QueryBudget:
    def __init__(self, limit: int, telemetry: Any | None = None, scenario: str = "") -> None:
        self.limit = max(1, int(limit))
        self.used = 0
        self.skipped: list[str] = []
        self.telemetry = telemetry
        self.scenario = scenario
        self._t0 = time.monotonic()

    def run(self, label: str, query: Callable[[], QueryResult[T]]) -> QueryResult[T]:
        if self.used >= self.limit:
            self.skipped.append(label)
            note = f"query budget reached ({self.limit} per cycle): {label} not queried"
            return QueryResult([], "budget", f"{label} (skipped)", [note], True)
        self.used += 1
        if self.telemetry is not None:
            self.telemetry.count("analysis_queries_total", 1, scenario=self.scenario, query=label)
        return query()

    @property
    def seconds(self) -> float:
        return time.monotonic() - self._t0

    def line(self) -> str:
        """Evidence line, e.g. "analysis of A: 5 queries in 0.12 s (budget 50)"."""
        text = (
            f"analysis of {self.scenario}: {self.used} queries in {self.seconds:.2f} s (budget {self.limit})"
        )
        return text + (f"; skipped: {', '.join(self.skipped)}" if self.skipped else "")
