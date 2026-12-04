"""Shared fakes for Yeaser's analysis ports (owner: Yeaser). Ragib and Ariful build against these.

    from tests.fakes.analysis import FakeIndicatorEvaluator, FakeAnalysisService, make_snapshot

`make_snapshot()` returns a realistic IndicatorSnapshot (defaults: corrected A at 02:05 BST, tier 1 fired).
`FakeIndicatorEvaluator` returns queued snapshots in order (the last one repeats) and records every call, so a
verifier test can script "still failing, then recovered". `FakeAnalysisService` returns whatever you give it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from chabagan.domain.slo.burn import Budget, TierResult
from chabagan.domain.slo.sli import ExclusionResult
from chabagan.domain.slo.snapshot import IndicatorSnapshot

AS_OF = datetime(2026, 12, 2, 20, 5, tzinfo=UTC)  # 02:05:00 BST
LADDER = [(1, "1h", "5m", 14.4), (2, "6h", "30m", 6.0), (3, "1d", "2h", 3.0), (4, "3d", "6h", 1.0)]
_UNITS = {"m": "minutes", "h": "hours", "d": "days"}


def _td(text: str) -> timedelta:
    return timedelta(**{_UNITS[text[-1]]: int(text[:-1])})


def make_snapshot(
    *,
    run_id: str = "RUN-0001",
    service: str = "payments-api",
    error_rate: float | None = 0.142,
    user_visible: int = 30_000,
    objective: float = 0.999,
    as_of: datetime = AS_OF,
    removed: dict[str, int] | None = None,
    kind: str = "availability",
    subject: str | None = None,
    severity_hint: str | None = None,
    config_version: int | None = 1,
    snapshot_id: int | None = None,
) -> IndicatorSnapshot:
    """A consistent snapshot: burn = error_rate / (1 - objective); tiers fire where burn >= factor."""
    allowed = 1 - objective
    no_data = error_rate is None
    burn = None if no_data else error_rate / allowed
    errors = 0 if no_data else round(error_rate * user_visible)
    tiers = [
        TierResult(t, _td(lw), _td(sw), f, burn, burn, burn is not None and burn >= f, "page", "")
        for t, lw, sw, f in LADDER
    ]
    fired = [t.tier for t in tiers if t.fired]
    removed = removed or {"canary-route": 0, "mesh-local-rate-limit": 0, "retried-attempt": 0}
    if severity_hint is None and fired:
        severity_hint = "SEV-1"
    allowed_failures = allowed * 100 * 30 * 86_400
    pct = 100 * errors / allowed_failures
    return IndicatorSnapshot(
        run_id=run_id,
        service=service,
        kind=kind,
        subject=subject,
        as_of=as_of,
        path="requests",
        objective=objective,
        sli=None if no_data else 1 - error_rate,
        error_rate=error_rate,
        totals={
            "seen": user_visible + sum(removed.values()),
            "raw_errors": errors,
            "user_visible": 0 if no_data else user_visible,
            "user_visible_errors": errors,
            "removed": sum(removed.values()),
        },
        exclusions=[
            ExclusionResult(k, True, v, None if no_data else 1 - error_rate, error_rate)
            for k, v in removed.items()
        ],
        single_window_burn={"window": "5m", "burn": burn, "events": user_visible},
        tiers=tiers,
        assumption={"mode": "sustained", "data_minutes": 5, "alternative": {}, "note": ""},
        budget=None if no_data else Budget(allowed_failures, errors, round(pct, 4), round(100 - pct, 4)),
        other_path={"path": "metrics", "sli": None if no_data else 1 - error_rate, "agrees": True},
        decision={
            "page": bool(fired),
            "fired_tiers": fired,
            "severity_hint": severity_hint,
            "reason": "no data"
            if no_data
            else ("tier 1 fired" if fired else "users are fine: no tier fired"),
            "subsets": [],
        },
        no_data=no_data,
        config_version=config_version,
        id=snapshot_id,
    )


def recovered_snapshot(**kw: Any) -> IndicatorSnapshot:
    """Baseline after a fix (0.07% errors, 0.7x burn, nothing fires)."""
    return make_snapshot(error_rate=0.0007, **kw)


@dataclass
class FakeIndicatorEvaluator:
    """IndicatorEvaluator fake. Queue snapshots; each evaluate() pops the next (the last one repeats)."""

    queue: list[IndicatorSnapshot] = field(default_factory=lambda: [make_snapshot()])
    calls: list[dict[str, Any]] = field(default_factory=list)

    def evaluate(
        self,
        run_id: str,
        service: str,
        at: datetime | None = None,
        kind: str = "availability",
        subject: str | None = None,
    ) -> IndicatorSnapshot:
        self.calls.append({"run_id": run_id, "service": service, "at": at, "kind": kind, "subject": subject})
        snap = self.queue.pop(0) if len(self.queue) > 1 else self.queue[0]
        return snap


@dataclass
class FakeAnalysisService:
    """AnalysisService fake: set `attribution`, `impact`, `bundle` to what your test needs."""

    attribution: Any = None
    impact: Any = None
    bundle: Any = None
    calls: list[tuple[str, str]] = field(default_factory=list)

    def correlate(self, incident_id: str) -> Any:
        self.calls.append(("correlate", incident_id))
        return self.bundle

    def attribute(self, incident_id: str) -> Any:
        self.calls.append(("attribute", incident_id))
        return self.attribution

    def assess_impact(self, incident_id: str) -> Any:
        self.calls.append(("assess_impact", incident_id))
        return self.impact
