"""World (R11 visibility): GET /world/{run_id}, GET /world/{run_id}/pull-requests (plan 6.1)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter

from chabagan.domain.shared.errors import NotFound
from chabagan.entrypoints.api.schemas.analysis_common import ContainerDep, fail, jsonable
from chabagan.entrypoints.api.security import Viewer

router = APIRouter(tags=["world"])


def _known(c: Any, run_id: str) -> None:
    if c.get("run_repository").get(run_id) is None:
        fail(NotFound("run", run_id))


@router.get("/world/{run_id}")
def world(run_id: str, c: ContainerDep, _: Viewer) -> dict[str, Any]:
    """Live (simulated cluster) values, the GitOps controllers, and the default remediation path."""
    _known(c, run_id)
    try:
        controllers = [jsonable(asdict(x)) for x in c.get("platform_context").controllers(run_id)]
    except KeyError:
        controllers = []
    return {
        "run_id": run_id,
        "live": c.get("world_state").snapshot(run_id),
        "controllers": controllers,
        "remediation_default": c.get("remediation_default"),
    }


@router.get("/world/{run_id}/pull-requests")
def pull_requests(run_id: str, c: ContainerDep, _: Viewer) -> list[dict[str, Any]]:
    """Revert PRs of this run: diff, CI report, saga steps, merge and sync times."""
    _known(c, run_id)
    return [jsonable(asdict(pr)) for pr in c.get("git_pr").pull_requests(run_id)]
