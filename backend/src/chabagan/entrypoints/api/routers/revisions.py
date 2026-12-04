"""GET /revisions: configuration changes of a run from every source, with author, merger and all times."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query

from chabagan.domain.shared.errors import DomainError
from chabagan.entrypoints.api.schemas.analysis_common import ContainerDep, fail, jsonable

router = APIRouter(tags=["revisions"])


@router.get("/revisions")
def revisions(
    c: ContainerDep,
    run_id: Annotated[str, Query(min_length=1)],
    path: Annotated[str | None, Query()] = None,
    object_name: Annotated[str | None, Query(alias="object")] = None,
    source: Annotated[str | None, Query(pattern="^(git|gitops|k8s_audit|feature_flag)$")] = None,
) -> dict[str, Any]:
    try:
        return jsonable(c.get("evidence_reader").revisions(run_id, path, object_name, source))
    except DomainError as err:
        fail(err)
