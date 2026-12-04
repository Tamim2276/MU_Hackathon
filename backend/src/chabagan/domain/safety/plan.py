"""Planned actions, verdicts and the arguments hash an approval is bound to (plan 4.5)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from chabagan.domain.safety.catalogue import ActionSpec
from chabagan.domain.safety.levels import AutonomyLevel, IdempotencyClass, LadderLevel


def args_hash(action_type: str, target: str, params: Mapping[str, Any]) -> str:
    """Approval binds to this hash: same type + target + params (key order ignored) -> same hash."""
    canonical = json.dumps(
        {"type": action_type, "target": target, "params": params}, sort_keys=True, default=str
    )
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class Verdict:
    guard: str
    outcome: str  # "pass" | "hold" | "refuse"
    reason: str
    facts: Mapping[str, Any] = field(default_factory=dict)  # structured details, e.g. who changed it and when


@dataclass(frozen=True)
class PlannedAction:
    order: int
    type: str
    target: str
    params: Mapping[str, Any]
    args_hash: str
    ladder_level: LadderLevel | None
    idempotency_class: IdempotencyClass
    reversible: str
    reversibility: str
    required_autonomy: AutonomyLevel | None
    out_of_band: bool
    allowlisted: bool
    target_service: str | None = None
    blast_radius: Mapping[str, Any] = field(default_factory=dict)
    id: str = ""
    verdicts: tuple[Verdict, ...] = ()
    decision: str = "pending"  # "allow" | "hold" | "refuse" once the safety chain ran
    status: str = "proposed"

    @classmethod
    def draft(
        cls,
        *,
        order: int,
        spec: ActionSpec,
        target: str,
        params: Mapping[str, Any],
        reversibility: str,
        target_service: str | None = None,
        blast_services: list[str] | None = None,
    ) -> PlannedAction:
        services = (
            blast_services if blast_services is not None else ([target_service] if target_service else [])
        )
        return cls(
            order=order,
            type=spec.type,
            target=target,
            params=dict(params),
            args_hash=args_hash(spec.type, target, params),
            ladder_level=spec.ladder_level,
            idempotency_class=spec.idempotency_class,
            reversible=spec.reversible,
            reversibility=reversibility,
            required_autonomy=spec.default_autonomy,
            out_of_band=spec.out_of_band,
            allowlisted=spec.allowlisted,
            target_service=target_service,
            blast_radius={"services": services},
        )

    def with_reversibility(self, note: str) -> PlannedAction:
        return replace(self, reversibility=note)

    def with_order(self, order: int) -> PlannedAction:
        return replace(self, order=order)


@dataclass(frozen=True)
class Plan:
    id: str
    incident_id: str
    version: int
    actions: tuple[PlannedAction, ...]
    status: str  # see PlanService for the values
    created_by: str
    created_at: datetime
    rationale: str = ""
    edited_from: str | None = None
    approval_requested_at: datetime | None = None

    @property
    def primary(self) -> PlannedAction:
        """The first action: the one the incident waits on."""
        return min(self.actions, key=lambda a: a.order)

    def action(self, action_id: str | None) -> PlannedAction | None:
        if action_id is None:
            return self.primary
        return next((a for a in self.actions if a.id == action_id), None)

    def with_action(self, action: PlannedAction) -> Plan:
        return replace(self, actions=tuple(action if a.id == action.id else a for a in self.actions))


@dataclass(frozen=True)
class ApprovalRecord:
    """A human decision on one action, bound to its arguments hash."""

    plan_id: str
    action_id: str
    args_hash: str
    decision: str  # approved | rejected | escalated
    actor: str
    role: str
    rationale: str
    created_at: datetime
