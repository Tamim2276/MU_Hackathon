"""Simulated GitOps controllers: Argo CD self-heal and Flux revert out-of-band edits (scenario G)."""

from __future__ import annotations

from chabagan.entrypoints import wiring
from chabagan.entrypoints.worker.loop import Loop


def run() -> None:
    wiring.shared().get("controller_sim").run_once()


LOOP = Loop(name="controller_sim", every_seconds=1, run=run)
