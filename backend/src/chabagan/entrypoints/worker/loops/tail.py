"""Tail loop: for runs in tail mode, write generated rows up to the scenario clock."""

from __future__ import annotations

from typing import Any

from chabagan.entrypoints.wiring.analysis import default_container
from chabagan.entrypoints.worker.loop import Loop


def extend_tails(container: Any) -> int:
    tail = container.get("tail")
    return sum(tail.run_once(r.id) for r in container.get("run_repository").list() if r.status == "tail")


LOOP = Loop(name="tail", every_seconds=1.0, run=lambda: extend_tails(default_container()))
