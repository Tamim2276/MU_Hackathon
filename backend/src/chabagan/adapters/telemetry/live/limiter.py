"""Bounded polling for live telemetry backends (14C-3).

A token bucket per backend keeps our own queries at or below `rate` per second (default 5), so analysis
never becomes load on the monitored system; a counter records how many queries each cycle used.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class TokenBucket:
    """`rate` tokens per second, at most `burst` saved up. `acquire` waits for a token."""

    def __init__(
        self,
        rate: float,
        burst: float | None = None,
        now: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate <= 0:
            raise ValueError("rate must be > 0")
        self.rate = rate
        self.burst = burst if burst is not None else max(1.0, rate)
        self._now = now
        self._sleep = sleep
        self._tokens = self.burst
        self._at = now()
        self._lock = threading.Lock()
        self.waited_seconds = 0.0

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = self._now()
                self._tokens = min(self.burst, self._tokens + (now - self._at) * self.rate)
                self._at = now
                if self._tokens >= 1 - 1e-9:  # tolerate float rounding after a computed wait
                    self._tokens = max(0.0, self._tokens - 1)
                    return
                wait = (1 - self._tokens) / self.rate
            self.waited_seconds += wait
            self._sleep(wait)


class QueryCounter:
    """Counts queries per backend; `cycle()` returns and resets the count of the current analysis cycle."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.total: dict[str, int] = {}
        self._cycle: dict[str, int] = {}

    def add(self, backend: str) -> None:
        with self._lock:
            self.total[backend] = self.total.get(backend, 0) + 1
            self._cycle[backend] = self._cycle.get(backend, 0) + 1

    def cycle(self) -> dict[str, int]:
        with self._lock:
            out, self._cycle = self._cycle, {}
        return out
