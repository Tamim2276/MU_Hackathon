"""Runs: POST /runs (replay), GET /runs, GET /runs/{id}, POST /runs/{id}/stop, POST /runs/{id}/advance."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Header, status

from chabagan.adapters.telemetry.fixture.part1 import FixtureError
from chabagan.application.usecases.analysis.replay import StartRun
from chabagan.domain.shared.errors import NotFound, ValidationFailed
from chabagan.domain.shared.time import format_display
from chabagan.entrypoints.api.schemas.analysis_common import ContainerDep, fail, jsonable
from chabagan.entrypoints.api.schemas.runs import AdvanceRequest, RunRequest

router = APIRouter(tags=["runs"])


def run_view(run: Any, store: Any) -> dict[str, Any]:
    body = jsonable(run)
    body["clock_display"] = format_display(run.clock_at, with_date=True)
    body["visible_requests"] = store.count_requests(run.id, until=run.clock_at)
    body["counts"] = run.notes.get("counts", {})
    body["gaps"] = run.notes.get("gaps", [])
    body["dataset"] = run.notes.get("dataset", "bundled")
    return body


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def start_run(
    req: RunRequest, c: ContainerDep, x_actor: Annotated[str | None, Header()] = None
) -> dict[str, Any]:
    try:
        run = c.get("replay").start(
            StartRun(req.scenario, req.reading, req.speed, x_actor or "anonymous", req.dataset)
        )
    except FixtureError as exc:
        if "unknown dataset" in str(exc):
            fail(NotFound("dataset", req.dataset))
        if "unknown scenario" in str(exc):
            fail(NotFound("scenario", f"{req.scenario}/{req.reading}"))
        fail(ValidationFailed("scenario", str(exc)))
    return run_view(run, c.get("telemetry_store"))


@router.get("/runs")
def list_runs(c: ContainerDep) -> list[dict[str, Any]]:
    store = c.get("telemetry_store")
    return [run_view(r, store) for r in c.get("run_repository").list()]


def _run(c: Any, run_id: str) -> Any:
    run = c.get("run_repository").get(run_id)
    if run is None:
        fail(NotFound("run", run_id))
    return run


@router.get("/runs/{run_id}")
def get_run(run_id: str, c: ContainerDep) -> dict[str, Any]:
    return run_view(_run(c, run_id), c.get("telemetry_store"))


@router.post("/runs/{run_id}/stop")
def stop_run(run_id: str, c: ContainerDep) -> dict[str, Any]:
    _run(c, run_id)
    return run_view(c.get("replay").stop(run_id), c.get("telemetry_store"))


@router.post("/runs/{run_id}/advance")
def advance_run(run_id: str, req: AdvanceRequest, c: ContainerDep) -> dict[str, Any]:
    """Move the scenario clock forward by whole ticks (demo 'skip ahead'; the worker does this on its own)."""
    _run(c, run_id)
    replay = c.get("replay")
    for _ in range(req.ticks):
        replay.tick(run_id)
    c.get("tail").run_once(run_id)
    return run_view(c.get("run_repository").get(run_id), c.get("telemetry_store"))
