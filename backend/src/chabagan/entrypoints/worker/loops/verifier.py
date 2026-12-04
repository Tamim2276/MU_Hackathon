"""Checks VERIFYING incidents each tick: verified recovery, re-plan, or compensate + escalate (4.13)."""

from __future__ import annotations

from chabagan.entrypoints import wiring
from chabagan.entrypoints.worker.loop import Loop


def run() -> None:
    wiring.shared().get("verifier").run_once()


LOOP = Loop(name="verifier", every_seconds=5, run=run)
