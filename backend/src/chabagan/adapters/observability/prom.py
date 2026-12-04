"""Prometheus SelfTelemetry adapter (R13): own metrics exposed at GET /metrics.

Metric names are prefixed ``chabagan_``; labels are whatever the caller passes. One registry per
process (not the global default) so tests stay isolated.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest

PREFIX = "chabagan_"
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)


def _metric_name(name: str) -> str:
    clean = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in name)
    return clean if clean.startswith(PREFIX) else PREFIX + clean


class PromTelemetry:
    """Implements the SelfTelemetry port with prometheus_client."""

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = registry or CollectorRegistry()
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, tuple[str, ...]], Counter] = {}
        self._histograms: dict[tuple[str, tuple[str, ...]], Histogram] = {}

    def _counter(self, name: str, labels: tuple[str, ...]) -> Counter:
        key = (_metric_name(name), labels)
        with self._lock:
            if key not in self._counters:
                self._counters[key] = Counter(
                    key[0], f"{name} (platform self-telemetry)", labels, registry=self.registry
                )
            return self._counters[key]

    def _histogram(self, name: str, labels: tuple[str, ...]) -> Histogram:
        key = (_metric_name(name), labels)
        with self._lock:
            if key not in self._histograms:
                self._histograms[key] = Histogram(
                    key[0],
                    f"{name} (platform self-telemetry)",
                    labels,
                    buckets=LATENCY_BUCKETS,
                    registry=self.registry,
                )
            return self._histograms[key]

    @contextmanager
    def span(self, name: str, **attributes: str) -> Iterator[None]:
        """Time a stage / tool call / LLM call: chabagan_span_seconds{span=...} and a status counter."""
        started = time.perf_counter()
        status = "ok"
        try:
            yield
        except BaseException:
            status = "error"
            raise
        finally:
            self._histogram("span_seconds", ("span",)).labels(span=name).observe(
                time.perf_counter() - started
            )
            self._counter("spans_total", ("span", "status")).labels(span=name, status=status).inc()

    def count(self, name: str, value: int = 1, **labels: str) -> None:
        keys = tuple(sorted(labels))
        counter = self._counter(name if name.endswith("_total") else f"{name}_total", keys)
        (counter.labels(**labels) if keys else counter).inc(value)

    def observe(self, name: str, value: float, **labels: str) -> None:
        keys = tuple(sorted(labels))
        hist = self._histogram(name, keys)
        (hist.labels(**labels) if keys else hist).observe(value)

    def render(self) -> bytes:
        """Prometheus text exposition of everything recorded in this process."""
        return generate_latest(self.registry)
