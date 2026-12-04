"""GET /observations: request rows, metric samples, log lines or spans of a run for a window (paged)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query

from chabagan.domain.shared.errors import DomainError
from chabagan.entrypoints.api.schemas.analysis_common import ContainerDep, fail, jsonable

router = APIRouter(tags=["observations"])


@router.get("/observations")
def observations(
    c: ContainerDep,
    run_id: Annotated[str, Query(min_length=1)],
    kind: Annotated[str, Query(pattern="^(requests|metrics|logs|spans)$")] = "requests",
    start: Annotated[datetime | None, Query(alias="from")] = None,
    end: Annotated[datetime | None, Query(alias="to")] = None,
    service: Annotated[str | None, Query()] = None,
    trace_id: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    try:
        return jsonable(
            c.get("evidence_reader").observations(run_id, kind, start, end, service, trace_id, limit, offset)
        )
    except DomainError as err:
        fail(err)
