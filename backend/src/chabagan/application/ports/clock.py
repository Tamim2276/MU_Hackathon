"""Clock port: the scenario clock for a replay, the wall clock otherwise. Always UTC."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    def now(self, run_id: str | None = None) -> datetime: ...
