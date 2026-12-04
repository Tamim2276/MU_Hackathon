"""Approval requests older than approvals.timeout_minutes escalate the incident (ET-61)."""

from __future__ import annotations

from chabagan.entrypoints import wiring
from chabagan.entrypoints.worker.loop import Loop


def run() -> None:
    wiring.shared().get("plan_service").expire_approvals()


LOOP = Loop(name="approval_timeouts", every_seconds=30, run=run)
