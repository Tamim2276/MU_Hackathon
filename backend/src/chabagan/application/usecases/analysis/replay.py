"""ReplayScenario — the Collect stage (BUILD_PLAN 4.7).

`start` ingests the fixture into the telemetry store, stores the context, seeds the simulated world with the
*current* values from the revisions and puts the scenario clock at `window.start`. Loading is not detecting:
the detector only sees rows with `ts <= clock`. `tick` advances the clock by 30 s;
after `window.end` the run is
in tail mode. `decision_time` from the context overrides the clock at window end.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from chabagan.application.ports.clock import Clock
from chabagan.application.ports.telemetry import IngestReport, RunRepository, TelemetryWriter
from chabagan.domain.shared.time import parse_instant
from chabagan.domain.telemetry import context as ctx
from chabagan.domain.telemetry.run import TICK, FixtureBundle, Run, world_seed


class FixtureSource(Protocol):
    def load(self, scenario: str, reading: str, dataset: str = "bundled") -> FixtureBundle: ...


class WorldSeeder(Protocol):
    """The part of Ragib's WorldState port that Collect uses."""

    def seed(self, run_id: str, objects: list[tuple[str, str, str]]) -> None: ...


@dataclass(frozen=True)
class StartRun:
    scenario: str
    reading: str = "corrected"
    speed: float = 10.0
    actor: str = "system"
    dataset: str = "bundled"  # where the fixture comes from (contract C2): bundled, seed-<n>, upload-<id>


def tail_profile(bundle: FixtureBundle) -> dict[str, Any]:
    """Per-class rates measured from the fixture; the tail repeats them while the fault is live."""
    rows = bundle.requests
    if not rows:
        return {}
    first = [r for r in rows if r.attempt_number == 1]
    stable = [r for r in first if not r.is_canary and not r.mesh_rejected]
    canary = [r for r in first if r.is_canary]
    routes = sorted({r.route for r in rows})
    services = sorted({r.service for r in rows})

    def rate(xs: list, pred: Callable[[Any], bool]) -> float:
        return sum(1 for x in xs if pred(x)) / len(xs) if xs else 0.0

    seconds = max(1.0, (bundle.window_end - bundle.window_start).total_seconds())
    return {
        "rps": bundle.requests_per_second or len(first) / seconds,
        "routes": routes,
        "services": services,
        "stable_error_rate": rate(stable, lambda r: r.failed),
        "canary_share": len(canary) / len(first) if first else 0.0,
        "canary_error_rate": rate(canary, lambda r: r.failed),
        "mesh_rejected_share": rate(first, lambda r: r.mesh_rejected),
        "retry_share": (len(rows) - len(first)) / len(first) if first else 0.0,
        "retry_error_rate": rate([r for r in rows if r.attempt_number > 1], lambda r: r.failed),
        "latency_ms": sorted(r.latency_ms for r in rows if r.latency_ms is not None)[len(rows) // 2]
        if any(r.latency_ms is not None for r in rows)
        else 40,
    }


class ReplayScenario:
    def __init__(
        self,
        fixtures: FixtureSource,
        store: TelemetryWriter,
        runs: RunRepository,
        clock: Clock,
        world: WorldSeeder | None = None,
    ) -> None:
        self.fixtures = fixtures
        self.store = store
        self.runs = runs
        self.clock = clock
        self.world = world

    def ingest(self, run_id: str, bundle: FixtureBundle) -> dict[str, dict[str, int]]:
        b = bundle.for_run(run_id)
        reports: list[IngestReport] = [
            self.store.write_requests(b.requests),
            self.store.write_metrics(b.metrics),
            self.store.write_counters(b.counters),
            self.store.write_logs(b.logs),
            self.store.write_spans(b.spans),
            self.store.write_changes(b.changes),
        ]
        inserted: dict[str, int] = {}
        duplicates: dict[str, int] = {}
        for r in reports:
            inserted.update(r.inserted)
            duplicates.update(r.duplicates)
        return {"inserted": inserted, "duplicates": duplicates}

    def start(self, cmd: StartRun) -> Run:
        if cmd.speed <= 0:
            raise ValueError("speed must be > 0")
        bundle = self.fixtures.load(cmd.scenario, cmd.reading, cmd.dataset)
        run_id = self.runs.next_id()
        advanced = bundle.kind in ("advanced", "variant")
        run = Run(
            id=run_id,
            scenario=bundle.scenario if not advanced else cmd.scenario,
            kind=bundle.kind,
            reading=cmd.reading,
            fixture_path=bundle.path,
            seed=bundle.seed,
            status="ingesting",
            window_start=bundle.window_start,
            window_end=bundle.window_end,
            # Advanced runs analyse "as of now" with 72 h of real windows: clock = window.end (4.7).
            clock_at=bundle.window_end if advanced else bundle.window_start,
            speed=cmd.speed,
            created_by=cmd.actor,
            created_at=self.clock.now(),
            notes={"title": bundle.title, "gaps": bundle.gaps, "notes": bundle.notes, "dataset": cmd.dataset},
        )
        self.runs.add(run, bundle.context, ctx.emergency_pattern(bundle.context))
        report = self.ingest(run_id, bundle)
        seed = world_seed(bundle.changes)
        if self.world is not None:
            self.world.seed(run_id, seed)
        run = run.with_(
            status="analysed" if advanced else "replaying",
            notes={
                **run.notes,
                "counts": bundle.counts(),
                "ingest": report,
                "unknown_services": bundle.unknown_services,
                "world_seed": [list(x) for x in seed],
                "tail_profile": tail_profile(bundle),
            },
        )
        self.runs.save(run)
        return run

    def tick(self, run_id: str) -> Run:
        """Advance the scenario clock by one tick (30 s). Replaying → tail after window.end."""
        run = self._get(run_id)
        if not run.active:
            return run
        clock = run.clock_at + TICK
        status = run.status
        if status == "replaying" and clock >= run.window_end:
            decision = run.notes.get("decision_time") or self.runs.context(run_id).get("decision_time")
            clock = parse_instant(decision) if decision else run.window_end
            clock = max(clock, run.window_end)
            status = "tail"
        run = run.with_(clock_at=clock, status=status)
        self.runs.save(run)
        return run

    def jump_to(self, run_id: str, at: datetime) -> Run:
        """Move the clock directly (tests and 'replay to end' in the UI). Never goes backwards."""
        run = self._get(run_id)
        while run.active and run.clock_at + TICK <= at:
            run = self.tick(run_id)
        return run

    def stop(self, run_id: str) -> Run:
        run = self._get(run_id)
        if run.status in ("replaying", "tail", "ingesting"):
            run = run.with_(status="stopped")
            self.runs.save(run)
        return run

    def _get(self, run_id: str) -> Run:
        run = self.runs.get(run_id)
        if run is None:
            raise KeyError(f"unknown run {run_id}")
        return run
