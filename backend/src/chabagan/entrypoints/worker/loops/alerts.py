"""Evaluates the three alerts every 10 s and stores each fire / clear with evidence (A8, 14B-3)."""

from __future__ import annotations

from chabagan.entrypoints import wiring
from chabagan.entrypoints.worker.loop import Loop


def run() -> None:
    wiring.shared().get("ops_service").evaluate()


LOOP = Loop(name="alerts", every_seconds=10, run=run)
