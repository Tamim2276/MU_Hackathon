"""Clock adapters: replay clock (scenario time stored on the run), system clock, fixed test clock."""

from __future__ import annotations

from datetime import UTC, datetime

from chabagan.application.ports.telemetry import RunRepository
from chabagan.domain.shared.time import to_utc


class SystemClock:
    def now(self, run_id: str | None = None) -> datetime:
        return datetime.now(UTC)


class FixedClock:
    def __init__(self, at: datetime) -> None:
        self.at = to_utc(at)

    def now(self, run_id: str | None = None) -> datetime:
        return self.at

    def set(self, at: datetime) -> None:
        self.at = to_utc(at)


class ReplayClock:
    """Scenario clock: `runs.clock_at` for a run; the fallback clock when no run is named."""

    def __init__(self, runs: RunRepository, fallback: SystemClock | FixedClock | None = None) -> None:
        self._runs = runs
        self._fallback = fallback or SystemClock()

    def now(self, run_id: str | None = None) -> datetime:
        if run_id is None:
            return self._fallback.now()
        run = self._runs.get(run_id)
        if run is None:
            raise KeyError(f"unknown run {run_id}")
        return run.clock_at
