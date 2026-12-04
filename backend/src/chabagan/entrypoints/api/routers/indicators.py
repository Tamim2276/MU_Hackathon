"""Indicators: GET /indicators, GET /indicators/{id}, POST /indicators/recompute (stored data, no ingest)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query

from chabagan.domain.shared.errors import DomainError, NotFound
from chabagan.entrypoints.api.schemas.analysis_common import ContainerDep, fail
from chabagan.entrypoints.api.schemas.slo import RecomputeRequest

router = APIRouter(tags=["indicators"])


@router.get("/indicators")
def latest_indicator(
    c: ContainerDep,
    run_id: Annotated[str, Query(min_length=1)],
    service: Annotated[str, Query(min_length=1)],
    kind: Annotated[str, Query()] = "availability",
    subject: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    if c.get("run_repository").get(run_id) is None:
        fail(NotFound("run", run_id))
    body = c.get("snapshots").latest(run_id, service, kind, subject)
    if body is None:  # nothing evaluated yet: evaluate as of the scenario clock and store it
        try:
            _, body = c.get("indicators").compute(run_id, service, kind=kind, subject=subject)
        except KeyError:
            fail(NotFound("service", service))
        except DomainError as err:
            fail(err)
    return body


@router.get("/indicators/{snapshot_id}")
def get_indicator(snapshot_id: int, c: ContainerDep) -> dict[str, Any]:
    body = c.get("snapshots").get(snapshot_id)
    if body is None:
        fail(NotFound("indicator snapshot", str(snapshot_id)))
    return body


@router.post("/indicators/recompute")
def recompute(req: RecomputeRequest, c: ContainerDep) -> list[dict[str, Any]]:
    try:
        return c.get("indicators").recompute(req.run_id, req.service)
    except DomainError as err:
        fail(err)
