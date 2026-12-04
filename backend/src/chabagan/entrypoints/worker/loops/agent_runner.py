"""Agent runner loop [Ragib] (R15): resumes the agent after a human decision changed the incident.

Off unless agent.yaml `runner.auto: true`, so the operator console drives the demo by default. A run starts
for an open incident with no run yet, or whose last run waited for a human and the status has moved since.
Taken-over incidents and the kill switch are respected inside the runtime.
"""

from __future__ import annotations

import logging
from typing import Any

from chabagan.entrypoints import wiring
from chabagan.entrypoints.worker.loop import Loop

log = logging.getLogger("worker.agent_runner")
CLOSED = ("RESOLVED", "ESCALATED")


def due(container: Any) -> list[str]:
    store = container.get("agent_store")
    out: list[str] = []
    for inc in container.get("incident_service").list():
        if inc["status"] in CLOSED or store.owner(inc["id"]):
            continue
        runs = store.runs(inc["id"])
        last = runs[-1] if runs else None
        if last is None or (last["status"] == "waiting_human" and last.get("end_status") != inc["status"]):
            out.append(inc["id"])
    return out


def run_due(container: Any) -> int:
    if not (container.get("agent_config").get("runner") or {}).get("auto", False):
        return 0
    started = 0
    for incident_id in due(container):
        try:
            container.get("agent_runtime").run(incident_id)
            started += 1
        except Exception:  # one incident must never stop the others
            log.exception("agent run failed for %s", incident_id)
    return started


LOOP = Loop(name="agent_runner", every_seconds=5, run=lambda: run_due(wiring.shared()))
