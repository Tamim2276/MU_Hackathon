"""Detector loop: evaluate every replaying, tail or analysed run as of its scenario clock."""

from __future__ import annotations

from typing import Any

from chabagan.entrypoints.wiring.analysis import default_container
from chabagan.entrypoints.worker.loop import Loop


def detect_all(container: Any) -> int:
    detector = container.get("detector")
    found = 0
    for run in container.get("run_repository").list():
        if run.status in ("replaying", "tail", "analysed"):  # analysed: advanced runs, clock at window end
            found += len(detector.tick(run.id))
    return found


LOOP = Loop(name="detector", every_seconds=1.0, run=lambda: detect_all(default_container()))
