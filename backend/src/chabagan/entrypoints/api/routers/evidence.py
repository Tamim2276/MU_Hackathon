"""Evidence: GET /evidence/{run_id}/{ref}, GET /evidence?incident_id=, GET /attributions/{id}, GET /query."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query

from chabagan.domain.shared.errors import DomainError
from chabagan.entrypoints.api.schemas.analysis_common import ContainerDep, fail, jsonable

router = APIRouter(tags=["evidence"])


@router.get("/evidence/{run_id}/{ref}")
def evidence_item(run_id: str, ref: str, c: ContainerDep) -> dict[str, Any]:
    """One evidence item, the query that produced it, and which attributions cite it."""
    try:
        return jsonable(c.get("evidence_reader").item(run_id, ref))
    except DomainError as err:
        fail(err)


@router.get("/evidence")
def incident_evidence(c: ContainerDep, incident_id: Annotated[str, Query(min_length=1)]) -> dict[str, Any]:
    """The latest attribution of an incident: cause, evidence with queries, ruled-out list, missing items."""
    try:
        return c.get("evidence_reader").for_incident(incident_id)
    except DomainError as err:
        fail(err)


@router.get("/attributions/{attribution_id}")
def attribution(attribution_id: str, c: ContainerDep) -> dict[str, Any]:
    try:
        return c.get("evidence_reader").attribution(attribution_id)
    except DomainError as err:
        fail(err)


@router.get("/query")
def run_query(
    c: ContainerDep,
    run_id: Annotated[str, Query(min_length=1)],
    q: Annotated[str, Query(min_length=1, max_length=2000)],
    lang: Annotated[str | None, Query(pattern="^(promql|logql|traceql|sql)$")] = None,
) -> dict[str, Any]:
    """Re-run an evidence query through the active adapter ("evidence links open the real query")."""
    try:
        return jsonable(c.get("evidence_reader").run_query(run_id, q, lang))
    except DomainError as err:
        fail(err)
