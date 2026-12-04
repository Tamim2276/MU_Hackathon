"""Verify a remediation (plan 4.13): cause removed vs symptom resolved, hold ticks, attempts limit.

Pure rules. The verifier loop supplies the readings (short-window burn of the user-visible
error rate at the last `hold_ticks` tick times) and whether the change is still live.

- cause_removed = every value our action set is still live (a controller revert undoes it).
- symptom_resolved = the short-window burn is <= 1 (error rate within objective) at each of the
  last `hold_ticks` ticks, all of them after the change was applied.
- recovered:        both true.
- worse:            burn above max(1, baseline x worse_factor) -> compensate + escalate (H).
- the change is gone, or the timeout passed without recovery:
  attempts used up -> exhausted (compensate + escalate);
  cause removed but symptom persists -> symptom_persists (M: re-plan with held shed_load);
  otherwise -> not_recovered (re-plan without the step already tried).
- otherwise:        wait for the next tick.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class VerificationConfig:
    hold_ticks: int = 3
    tick_seconds: int = 30
    timeout_seconds: int = 600
    worse_factor: float = 1.1
    max_attempts: int = 2

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any], max_attempts: int = 2) -> VerificationConfig:
        return cls(
            hold_ticks=int(raw.get("hold_ticks", 3)),
            tick_seconds=int(raw.get("tick_seconds", 30)),
            timeout_seconds=int(raw.get("timeout_seconds", 600)),
            worse_factor=float(raw.get("worse_factor", 1.1)),
            max_attempts=max_attempts,
        )


@dataclass(frozen=True)
class Reading:
    at: datetime
    burn: float | None  # short-window burn: error rate / allowed error rate; None = no data

    @property
    def within_objective(self) -> bool:
        return self.burn is not None and self.burn <= 1.0


@dataclass(frozen=True)
class Outcome:
    kind: str  # wait | recovered | symptom_persists | not_recovered | worse | exhausted
    reason: str

    @property
    def final(self) -> bool:
        return self.kind != "wait"


def judge(
    *,
    cause_removed: bool,
    readings: list[Reading],
    baseline: Reading | None,
    applied_at: datetime,
    now: datetime,
    failed_attempts: int,
    cfg: VerificationConfig,
) -> Outcome:
    """`readings` oldest first, the last one at `now`; `failed_attempts` before this one."""
    latest = readings[-1] if readings else None
    after = [r for r in readings if r.at >= applied_at]
    elapsed = (now - applied_at).total_seconds()
    if (
        latest is not None
        and latest.at > applied_at
        and latest.burn is not None
        and baseline is not None
        and baseline.burn is not None
        and latest.burn > max(1.0, baseline.burn * cfg.worse_factor)
    ):
        return Outcome(
            "worse", f"error rate got worse after the change: burn {baseline.burn:g} -> {latest.burn:g}"
        )
    resolved = len(after) >= cfg.hold_ticks and all(r.within_objective for r in after[-cfg.hold_ticks :])
    if cause_removed and resolved:
        return Outcome(
            "recovered", f"cause removed and error rate within objective for {cfg.hold_ticks} ticks"
        )
    gone = not cause_removed and elapsed > 0
    if not gone and elapsed < cfg.timeout_seconds:
        return Outcome("wait", "waiting for recovery")
    if failed_attempts + 1 >= cfg.max_attempts:
        why = "the change is no longer live" if gone else "not recovered in time"
        return Outcome("exhausted", f"{why}; {failed_attempts + 1} of {cfg.max_attempts} attempts used")
    if gone:
        return Outcome("not_recovered", "the change is no longer live (reverted); cause not removed")
    if cause_removed:
        return Outcome("symptom_persists", "cause removed, symptom persists")
    return Outcome("not_recovered", f"not recovered within {cfg.timeout_seconds} s")
