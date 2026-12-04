"""GitOps sync: merged revert PRs go live when their controller would sync them (R11)."""

from __future__ import annotations

from chabagan.entrypoints import wiring
from chabagan.entrypoints.worker.loop import Loop


def run() -> None:
    wiring.shared().get("gitops_sync").run_once()


LOOP = Loop(name="gitops_sync", every_seconds=1, run=run)
