"""Plan request bodies and the 6.5 plan shape."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from chabagan.domain.safety import Plan, PlannedAction
from chabagan.entrypoints.api.schemas.attribution import FieldChangeIn
from chabagan.entrypoints.api.schemas.incidents import iso_z

_REVERSIBLE = {"yes": True, "no": False}


class PlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # leave mechanism out to use the latest attribution's plan_request (mechanism, target, changes)
    mechanism: str | None = None
    target: str | None = None
    target_service: str | None = None
    changes: list[FieldChangeIn] = Field(default_factory=list)
    # None = config/platform.yaml `remediation.adapter` (R11 S3 swap: simulated_cluster <-> git_pr)
    remediation_adapter: Literal["simulated_cluster", "git_pr"] | None = None
    missing: list[str] = Field(default_factory=list)


class ActionIn(BaseModel):
    type: str
    target: str
    params: dict[str, Any] = Field(default_factory=dict)
    reversibility: str | None = None
    target_service: str | None = None


class PlanEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actions: list[ActionIn] = Field(min_length=1)
    rationale: str


class ApprovalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str
    action_id: str | None = None
    decision: Literal["approved", "rejected", "escalated"]
    args_hash: str
    rationale: str = ""


def action_out(a: PlannedAction) -> dict[str, Any]:
    services = list(a.blast_radius.get("services", []))
    return {
        "id": a.id,
        "order": a.order,
        "type": a.type,
        "ladder_level": a.ladder_level.value if a.ladder_level else None,
        "target": a.target,
        "params": dict(a.params),
        "args_hash": a.args_hash,
        "idempotency_class": a.idempotency_class.value,
        "reversible": _REVERSIBLE.get(a.reversible, a.reversible),
        "reversibility": a.reversibility,
        "blast_radius": ", ".join(services) if services else "none",
        "required_autonomy": a.required_autonomy.value if a.required_autonomy else None,
        "out_of_band": a.out_of_band,
        "verdicts": [{"guard": v.guard, "outcome": v.outcome, "reason": v.reason} for v in a.verdicts],
        "decision": a.decision,
        "status": a.status,
    }


def plan_out(p: Plan) -> dict[str, Any]:
    return {
        "id": p.id,
        "incident_id": p.incident_id,
        "version": p.version,
        "status": p.status,
        "created_by": p.created_by,
        "created_at": iso_z(p.created_at),
        "rationale": p.rationale,
        "edited_from": p.edited_from,
        "approval_requested_at": iso_z(p.approval_requested_at),
        "actions": [action_out(a) for a in sorted(p.actions, key=lambda a: a.order)],
    }
