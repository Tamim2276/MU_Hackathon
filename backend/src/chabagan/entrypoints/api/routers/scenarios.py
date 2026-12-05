"""GET /scenarios (what can be replayed) and GET /services (service directory, owners, edge path)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query

from chabagan.adapters.telemetry.fixture.datasets import DatasetError
from chabagan.domain.shared.errors import NotFound
from chabagan.entrypoints.api.schemas.analysis_common import ContainerDep, fail, jsonable

router = APIRouter(tags=["scenarios"])


@router.get("/scenarios")
def list_scenarios(
    c: ContainerDep, dataset: Annotated[str, Query(max_length=64)] = "bundled"
) -> list[dict[str, Any]]:
    """What can be replayed from one dataset (contract C2; default `bundled`), each entry tagged with it."""
    try:
        entries = c.get("datasets").entries(dataset)
    except DatasetError:
        fail(NotFound("dataset", dataset))
    return [{"dataset": dataset, **jsonable(e)} for e in entries]


@router.get("/services")
def list_services(c: ContainerDep, run_id: Annotated[str | None, Query()] = None) -> dict[str, Any]:
    runs = c.get("run_repository")
    if run_id is None:
        all_runs = runs.list()
        if not all_runs:
            return {"run_id": None, "services": [], "edge_path": []}
        run_id = all_runs[-1].id
    elif runs.get(run_id) is None:
        fail(NotFound("run", run_id))
    pc = c.get("platform_context")
    return {
        "run_id": run_id,
        "services": jsonable(pc.services(run_id)),
        "edge_path": pc.edge_path(run_id),
    }
