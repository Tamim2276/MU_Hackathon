"""SelfTelemetry port: the platform's own traces and metrics (R13).

Framework-free. Adapters: noop (A1), prom and otel (A8).
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Protocol


class SelfTelemetry(Protocol):
    """One span per stage, tool call and LLM call; counters and observations for own metrics."""

    def span(self, name: str, **attributes: str) -> AbstractContextManager[None]: ...

    def count(self, name: str, value: int = 1, **labels: str) -> None: ...

    def observe(self, name: str, value: float, **labels: str) -> None: ...
