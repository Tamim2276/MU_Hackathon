"""PlatformContext implemented over the stored run context (works with any RunRepository)."""

from __future__ import annotations

from typing import Any

from chabagan.application.ports.telemetry import RunRepository
from chabagan.domain.telemetry import context as ctx
from chabagan.domain.telemetry.models import ControllerInfo, MeshInfo, ServiceInfo


class StoredPlatformContext:
    def __init__(self, runs: RunRepository) -> None:
        self._runs = runs

    def services(self, run_id: str) -> list[ServiceInfo]:
        return ctx.services(self._runs.context(run_id))

    def edge_path(self, run_id: str) -> list[str]:
        return ctx.edge_path(self._runs.context(run_id))

    def controllers(self, run_id: str) -> list[ControllerInfo]:
        return ctx.controllers(self._runs.context(run_id))

    def mesh(self, run_id: str) -> MeshInfo:
        return ctx.mesh(self._runs.context(run_id))

    def emergency_pattern(self, run_id: str) -> str:
        return ctx.emergency_pattern(self._runs.context(run_id))

    def facts(self, run_id: str) -> dict[str, Any]:
        return dict(self._runs.context(run_id))
