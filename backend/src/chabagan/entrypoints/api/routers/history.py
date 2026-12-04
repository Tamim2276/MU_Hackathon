"""GET /history/{entity_id}: the decision history of an incident, plan, action, execution, ... (plan 6.1)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from chabagan.domain.shared.errors import NotFound
from chabagan.entrypoints.api.deps import IncidentSvc
from chabagan.entrypoints.api.schemas.history import history_entry
from chabagan.entrypoints.api.security import Viewer

router = APIRouter(tags=["history"])


@router.get("/history/{entity_id}")
def get_history(
    entity_id: str,
    svc: IncidentSvc,
    _: Viewer,
) -> list[dict[str, Any]]:
    events = svc.record_history(entity_id)
    if not events:
        raise NotFound("record", entity_id)
    return [history_entry(e) for e in events]
