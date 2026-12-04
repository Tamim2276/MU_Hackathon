"""WorldState port (plan 4.6): the simulated world, seeded by the replay, read by the tail generator."""

from __future__ import annotations

from typing import Protocol


class WorldState(Protocol):
    def seed(self, run_id: str, objects: list[tuple[str, str, str]]) -> None: ...  # (target, field, value)
    def read(self, run_id: str, target: str, field: str) -> str | None: ...
    def snapshot(self, run_id: str) -> dict[str, dict[str, str]]: ...
    def write(
        self, run_id: str, target: str, field: str, value: str
    ) -> None: ...  # used by the remediation adapter
