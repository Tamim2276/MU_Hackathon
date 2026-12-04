"""Per-minute request statistics of one API instance (R13 own SLO, 14B-2 platform tiles, 14B-4).

Framework-free: the HTTP middleware records each request here; a flusher writes the closed minutes
to the shared store (``platform_minutes``) so every instance and the worker see the same numbers.
Latency is kept as bucket counts so minutes from two instances can be merged and a p95 computed.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime

# Upper bucket edges in milliseconds; the last bucket is "+Inf".
BUCKETS_MS: tuple[float, ...] = (5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000)


def minute_of(at: datetime) -> datetime:
    """The UTC minute an instant falls in."""
    return at.astimezone(UTC).replace(second=0, microsecond=0)


def bucket_index(ms: float) -> int:
    for i, edge in enumerate(BUCKETS_MS):
        if ms <= edge:
            return i
    return len(BUCKETS_MS)


def percentile_ms(buckets: list[int], q: float) -> float | None:
    """Upper edge of the bucket holding quantile q (conservative: never under-reports latency)."""
    total = sum(buckets)
    if total == 0:
        return None
    rank = q * total
    seen = 0
    for i, n in enumerate(buckets):
        seen += n
        if seen >= rank:
            return BUCKETS_MS[i] if i < len(BUCKETS_MS) else float(BUCKETS_MS[-1]) * 2
    return float(BUCKETS_MS[-1]) * 2


def merge_buckets(a: list[int], b: list[int]) -> list[int]:
    size = max(len(a), len(b), len(BUCKETS_MS) + 1)
    a = a + [0] * (size - len(a))
    b = b + [0] * (size - len(b))
    return [x + y for x, y in zip(a, b, strict=True)]


@dataclass
class MinuteStats:
    requests: int = 0
    errors: int = 0
    buckets: list[int] = field(default_factory=lambda: [0] * (len(BUCKETS_MS) + 1))

    def add(self, duration_ms: float, error: bool) -> None:
        self.requests += 1
        self.errors += int(error)
        self.buckets[bucket_index(duration_ms)] += 1


class RequestStats:
    """Thread-safe per-minute counters for this process. A 5xx response counts as an error."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._minutes: dict[datetime, MinuteStats] = {}

    def record(self, duration_ms: float, status_code: int, at: datetime | None = None) -> None:
        key = minute_of(at or datetime.now(UTC))
        with self._lock:
            self._minutes.setdefault(key, MinuteStats()).add(duration_ms, status_code >= 500)

    def drain(self) -> dict[datetime, MinuteStats]:
        """Take every minute recorded so far (the flusher merges them into the shared store)."""
        with self._lock:
            out, self._minutes = self._minutes, {}
        return out

    def requeue(self, minutes: dict[datetime, MinuteStats]) -> None:
        """Put drained minutes back (the store was unreachable); counts add to anything new."""
        with self._lock:
            for key, old in minutes.items():
                cur = self._minutes.setdefault(key, MinuteStats())
                cur.requests += old.requests
                cur.errors += old.errors
                cur.buckets = [a + b for a, b in zip(cur.buckets, old.buckets, strict=True)]

    def pending(self) -> dict[datetime, MinuteStats]:
        with self._lock:
            return {k: MinuteStats(v.requests, v.errors, list(v.buckets)) for k, v in self._minutes.items()}


@dataclass(frozen=True)
class OwnSlo:
    """The platform's own SLO over a window (config platform.yaml → self_slo)."""

    window_minutes: int
    requests: int
    errors: int
    availability: float | None
    p95_ms: float | None
    request_rate_per_s: float | None
    objective: float
    p95_target_ms: float

    @property
    def met(self) -> bool | None:
        if self.availability is None or self.p95_ms is None:
            return None
        return self.availability >= self.objective and self.p95_ms <= self.p95_target_ms


def own_slo(
    minutes: list[tuple[int, int, list[int]]],
    window_minutes: int,
    objective: float,
    p95_target_ms: float,
    rate_minutes: int = 1,
    recent: list[tuple[int, int, list[int]]] | None = None,
) -> OwnSlo:
    """Availability and p95 over the window; request rate over the last `rate_minutes` (`recent`)."""
    requests = sum(m[0] for m in minutes)
    errors = sum(m[1] for m in minutes)
    buckets: list[int] = []
    for m in minutes:
        buckets = merge_buckets(buckets, m[2])
    recent_reqs = sum(m[0] for m in (recent if recent is not None else []))
    return OwnSlo(
        window_minutes=window_minutes,
        requests=requests,
        errors=errors,
        availability=None if requests == 0 else 1 - errors / requests,
        p95_ms=percentile_ms(buckets, 0.95) if buckets else None,
        request_rate_per_s=None if recent is None else recent_reqs / (60 * rate_minutes),
        objective=objective,
        p95_target_ms=p95_target_ms,
    )
