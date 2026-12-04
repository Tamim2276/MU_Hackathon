from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Loop:
    """A background job. Put `LOOP = Loop(...)` in a module inside entrypoints/worker/loops/."""

    name: str
    every_seconds: float
    run: Callable[[], None]
