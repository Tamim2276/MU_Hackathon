"""Counter maths for 72 h of 1-minute counters (BUILD_PLAN 4.8, R8).

    increase(values)  sum of the differences of consecutive non-null points; a drop is a counter reset,
                      so the new value is added instead of the negative difference; pairs that touch a
                      null (scrape gap) are skipped and the missing points are reported, never read as zero.
    gauges            are values, not increases.
    selection         only aggregate series go into totals; a series with a breakdown label (pod, route,
                      merchant) is used for its own SLI and never added into a total.

A `Minutes` series holds one value per minute index: the increase that ended at that point (None = no data).
Prefix sums make any look-back window O(1), so every minute of 72 h can be evaluated.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

BREAKDOWN_LABELS = ("pod", "route", "merchant")


class CounterLike(Protocol):
    """Structural type: `CounterSeries` from domain.telemetry.models."""

    name: str
    labels: dict[str, str]
    values: list[float | None]
    kind: str
    start: datetime
    step_seconds: int


@dataclass(frozen=True)
class Increase:
    value: float
    missing_points: int
    resets: int


def step_deltas(values: Sequence[float | None]) -> list[float | None]:
    """Increase ending at each point: point 0 has nothing before it (0); a pair touching a null is None."""
    out: list[float | None] = [None if not values or values[0] is None else 0.0]
    for prev, cur in zip(values, values[1:], strict=False):
        if prev is None or cur is None:
            out.append(None)
        elif cur < prev:
            out.append(cur)  # counter reset: the counter restarted from zero
        else:
            out.append(cur - prev)
    return out


def increase(values: Sequence[float | None]) -> Increase:
    """ET-71: [10, 20, 5, 15] -> 25 (10 + reset to 5 + 10)."""
    pairs = list(zip(values, values[1:], strict=False))
    value = sum((b if b < a else b - a) for a, b in pairs if a is not None and b is not None)
    resets = sum(1 for a, b in pairs if a is not None and b is not None and b < a)
    return Increase(float(value), sum(1 for v in values if v is None), resets)


def is_breakdown(labels: dict[str, str]) -> bool:
    return any(k in labels for k in BREAKDOWN_LABELS)


def aggregate_only(series: Iterable[CounterLike]) -> list[CounterLike]:
    """ET-73: breakdown series (pod / route / merchant) are never added into totals."""
    return [s for s in series if not is_breakdown(s.labels)]


def matches(labels: dict[str, str], want: dict[str, str | tuple[str, ...]]) -> bool:
    """Exact label match; a tuple means any of these values; a value ending in `xx` is a class (`5xx`)."""
    for key, expected in want.items():
        have = labels.get(key)
        options = expected if isinstance(expected, tuple) else (expected,)
        if not any(_one(have, o) for o in options):
            return False
    return True


def _one(have: str | None, expected: str) -> bool:
    if have is None:
        return False
    if expected.endswith("xx") and len(expected) == 3:
        return have[:1] == expected[0] and len(have) == 3 and have.isdigit()
    return have == expected


@dataclass
class Minutes:
    """Per-minute values with prefix sums; `None` marks a minute with no data."""

    start: datetime
    step: timedelta
    values: list[float | None]

    def __post_init__(self) -> None:
        self._sum = [0.0]
        self._gap = [0]
        for v in self.values:
            self._sum.append(self._sum[-1] + (v or 0.0))
            self._gap.append(self._gap[-1] + (v is None))

    @classmethod
    def of_counter(cls, s: CounterLike) -> Minutes:
        vals = list(s.values) if s.kind == "gauge" else step_deltas(s.values)
        return cls(s.start, timedelta(seconds=s.step_seconds), vals)

    @classmethod
    def total(cls, parts: list[Minutes], start: datetime, step: timedelta, length: int) -> Minutes:
        """Sum of several series minute by minute; a minute is missing if any part is missing it."""
        if not parts:
            return cls(start, step, [0.0] * length)
        vals: list[float | None] = []
        for i in range(length):
            row = [p.values[i] if i < len(p.values) else None for p in parts]
            vals.append(None if any(v is None for v in row) else float(sum(row)))  # type: ignore[arg-type]
        return cls(start, step, vals)

    def __len__(self) -> int:
        return len(self.values)

    def index_at(self, at: datetime) -> int:
        """Last minute index whose point is at or before `at` (clamped to the data)."""
        i = int((at - self.start) / self.step)
        return max(-1, min(i, len(self.values) - 1))

    def time_of(self, i: int) -> datetime:
        return self.start + i * self.step

    def window(self, end: int, minutes: int) -> tuple[float, int, int]:
        """(sum, minutes with data, minutes missing) over the `minutes` minutes ending at index `end`."""
        if end < 0:
            return 0.0, 0, 0
        lo = max(0, end - minutes + 1)
        n = end - lo + 1
        missing = self._gap[end + 1] - self._gap[lo]
        return self._sum[end + 1] - self._sum[lo], n - missing, missing

    def gaps(self) -> list[tuple[int, int]]:
        """Runs of missing minutes as (first, last) index pairs."""
        out: list[tuple[int, int]] = []
        first: int | None = None
        for i, v in enumerate(self.values):
            if v is None and first is None:
                first = i
            elif v is not None and first is not None:
                out.append((first, i - 1))
                first = None
        if first is not None:
            out.append((first, len(self.values) - 1))
        return out

    def first_positive(self) -> int | None:
        return next((i for i, v in enumerate(self.values) if v), None)
