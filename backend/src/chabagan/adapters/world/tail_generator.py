"""Tail generator (BUILD_PLAN 4.7 step 4): after `window.end`, new request rows and window metrics every tick.

The world model reads the simulated cluster state:
- a field that still holds the faulty value seeded from the fixture → the fixture's own measured
  rates continue (stable error rate, canary failures, mesh shedding, retries — all taken from the
  fixture rows, nothing hard-coded);
- a connection/limit field set to 0 → every request fails;
- every faulty field changed away → baseline (0.07% by default).
The RNG is seeded by run id and second, so a tail is reproducible.
"""

from __future__ import annotations

import random
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from chabagan.domain.telemetry.models import MetricSample, RequestObservation
from chabagan.domain.telemetry.run import Run

BASELINE_ERROR_RATE = 0.0007
ZERO_MEANS_DOWN = ("maxConnections", "MaxPendingRequests", "MaxRequests", "tokens_per_fill", "max_tokens")


class WorldReader(Protocol):
    def read(self, run_id: str, target: str, field: str) -> str | None: ...

    def snapshot(self, run_id: str) -> dict[str, dict[str, str]]: ...


class InMemoryWorld:
    """Stand-in for Ragib's WorldState (R4) until it lands. Same method names."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._state: dict[str, dict[str, dict[str, str]]] = {}

    def seed(self, run_id: str, objects: list[tuple[str, str, str]]) -> None:
        with self._lock:
            run = self._state.setdefault(run_id, {})
            for target, field, value in objects:
                run.setdefault(target, {})[field] = value

    def read(self, run_id: str, target: str, field: str) -> str | None:
        return self._state.get(run_id, {}).get(target, {}).get(field)

    def write(self, run_id: str, target: str, field: str, value: str) -> None:
        with self._lock:
            self._state.setdefault(run_id, {}).setdefault(target, {})[field] = value

    def snapshot(self, run_id: str) -> dict[str, dict[str, str]]:
        return {t: dict(f) for t, f in self._state.get(run_id, {}).items()}


@dataclass(frozen=True)
class WorldCondition:
    mode: str  # "fault" | "down" | "recovered" | "unchanged"
    reason: str
    faulty_fields: list[str]


def assess(run: Run, world: WorldReader) -> WorldCondition:
    seeded = [tuple(x) for x in run.notes.get("world_seed", [])]
    if not seeded:
        return WorldCondition(
            "unchanged", "no configuration change in the fixture; fixture rates continue", []
        )
    live_faults: list[str] = []
    for target, field, value in seeded:
        live = world.read(run.id, target, field)
        if live is not None and live.strip() == "0" and field.endswith(ZERO_MEANS_DOWN):
            return WorldCondition("down", f"{target} {field} = 0: no capacity, every request fails", [field])
        if live is None or live == value:
            live_faults.append(f"{target} {field}={value}")
    if live_faults:
        return WorldCondition("fault", "faulty value still live: " + "; ".join(live_faults), live_faults)
    return WorldCondition("recovered", "every changed field differs from the faulty value: baseline", [])


class TailGenerator:
    def __init__(self, baseline_error_rate: float = BASELINE_ERROR_RATE) -> None:
        self.baseline = baseline_error_rate

    def rows(
        self, run: Run, world: WorldReader, after: datetime, until: datetime, first_seq: int
    ) -> tuple[list[RequestObservation], list[MetricSample], WorldCondition]:
        """Rows for every whole second in (after, until]; plus the window metrics for that span."""
        profile: dict[str, Any] = run.notes.get("tail_profile") or {}
        cond = assess(run, world)
        rps = max(1, round(float(profile.get("rps", 100))))
        routes = profile.get("routes") or ["/"]
        service = (profile.get("services") or ["unknown"])[0]
        latency = int(profile.get("latency_ms", 40))
        faulty = cond.mode in ("fault", "unchanged")
        out: list[RequestObservation] = []
        seq = first_seq
        second = after.replace(microsecond=0) + timedelta(seconds=1)
        while second <= until:
            rng = random.Random(f"{run.id}:{int(second.timestamp())}")
            for i in range(rps):
                canary = faulty and rng.random() < float(profile.get("canary_share", 0.0))
                shed = faulty and not canary and rng.random() < float(profile.get("mesh_rejected_share", 0.0))
                if cond.mode == "down":
                    failed = True
                elif canary:
                    failed = rng.random() < float(profile.get("canary_error_rate", 0.0))
                elif shed:
                    failed = True
                elif faulty:
                    failed = rng.random() < float(profile.get("stable_error_rate", self.baseline))
                else:
                    failed = rng.random() < self.baseline
                out.append(
                    RequestObservation(
                        run_id=run.id,
                        seq=seq,
                        ts=second,
                        route=routes[i % len(routes)],
                        service=service,
                        outcome="error" if failed else "success",
                        attempt_number=1,
                        is_canary=canary,
                        mesh_rejected=shed,
                        latency_ms=latency,
                        origin="tail",
                    )
                )
                seq += 1
                retry_share = float(profile.get("retry_share", 0.0))
                if failed and faulty and retry_share > 0 and rng.random() < min(1.0, retry_share * 3):
                    out.append(
                        RequestObservation(
                            run.id,
                            seq,
                            second,
                            routes[i % len(routes)],
                            service,
                            "error"
                            if rng.random() < float(profile.get("retry_error_rate", 1.0))
                            else "success",
                            2,
                            False,
                            False,
                            latency,
                            "tail",
                        )
                    )
                    seq += 1
            second += timedelta(seconds=1)
        metrics = self._metrics(run, out, after, until) if out else []
        return out, metrics, cond

    @staticmethod
    def _metrics(
        run: Run, rows: list[RequestObservation], after: datetime, until: datetime
    ) -> list[MetricSample]:
        """Edge window metrics for the span: first attempts only, split by rollout like the fixture."""
        first = [r for r in rows if r.attempt_number == 1]
        start = after + timedelta(seconds=1)
        stamp = int(start.timestamp())
        base = {"service": first[0].service, "source": "gateway-edge"} if first else {}
        out = []
        for name, pred in (
            ("http_requests_total", lambda r: True),
            ("http_requests_errors_total", lambda r: r.failed),
        ):
            out.append(
                MetricSample(
                    run.id,
                    f"TAIL-{stamp}-{name}",
                    name,
                    dict(base),
                    start,
                    until,
                    float(sum(1 for r in first if pred(r))),
                    "tail",
                )
            )
            for rollout, is_canary in (("stable", False), ("canary", True)):
                out.append(
                    MetricSample(
                        run.id,
                        f"TAIL-{stamp}-{name}-{rollout}",
                        name,
                        {**base, "rollout": rollout},
                        start,
                        until,
                        float(sum(1 for r in first if r.is_canary == is_canary and pred(r))),
                        "tail",
                    )
                )
        out.append(
            MetricSample(
                run.id,
                f"TAIL-{stamp}-shed",
                "http_requests_errors_total",
                {**base, "status": "429"},
                start,
                until,
                float(sum(1 for r in first if r.mesh_rejected)),
                "tail",
            )
        )
        return out
