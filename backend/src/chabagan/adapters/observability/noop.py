"""No-op SelfTelemetry adapter: safe default until the prom/otel adapters land (A8)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager


class NoopTelemetry:
    """Implements the SelfTelemetry port and records nothing."""

    @contextmanager
    def span(self, name: str, **attributes: str) -> Iterator[None]:
        """Open a span that does nothing."""
        yield

    def count(self, name: str, value: int = 1, **labels: str) -> None:
        """Ignore a counter increment."""

    def observe(self, name: str, value: float, **labels: str) -> None:
        """Ignore an observation."""
