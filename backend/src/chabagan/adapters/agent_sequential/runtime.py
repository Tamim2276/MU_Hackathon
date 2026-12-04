"""Sequential runtime (R15): the same specialists driven by a plain loop, no graph library (fallback)."""

from __future__ import annotations

from typing import Any

from chabagan.application.agent.supervisor import AgentCore


class SequentialRuntime:
    """Same agents, default-move order unless the supervisor allows a suggestion; no graph library."""

    name = "sequential"

    def __init__(self, core: AgentCore) -> None:
        self.core = core

    def run(self, incident_id: str, *, max_steps: int | None = None) -> dict[str, Any]:
        return self.core.run_sequential(incident_id, max_steps=max_steps)
