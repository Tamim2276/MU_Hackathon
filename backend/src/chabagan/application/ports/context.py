"""PlatformContext port — scenario facts: service directory, edge path, controllers, mesh (BUILD_PLAN 4.6)."""

from __future__ import annotations

from typing import Any, Protocol

from chabagan.domain.telemetry.models import ControllerInfo, MeshInfo, ServiceInfo


class PlatformContext(Protocol):
    def services(self, run_id: str) -> list[ServiceInfo]: ...

    def edge_path(self, run_id: str) -> list[str]: ...

    def controllers(self, run_id: str) -> list[ControllerInfo]: ...

    def mesh(self, run_id: str) -> MeshInfo: ...

    def emergency_pattern(self, run_id: str) -> str: ...

    def facts(self, run_id: str) -> dict[str, Any]: ...
