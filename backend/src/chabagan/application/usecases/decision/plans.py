"""PlanService (R3 S3): propose a plan, run the safety chain, approvals, plan edits, approval timeouts.

The first action of a plan decides what the incident waits on:
refuse -> ESCALATED (guard + reason) · hold -> AWAITING_APPROVAL · allow (L3) -> EXECUTING,
and an `execute` outbox message is queued for the executor (R4).
Approvals bind to the action's exact arguments hash and must come from a named human.
Approval requests time out on the wall clock and escalate; they are never auto-approved.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.actions import EXECUTE_TOPIC, request_hash
from chabagan.domain.lifecycle import Incident, Stamp
from chabagan.domain.remediation.execution import Execution
from chabagan.domain.safety import (
    Approval,
    ApprovalRecord,
    AutonomyLevel,
    Controller,
    GuardContext,
    LastChange,
    Mechanism,
    Plan,
    PlanInput,
    PlannedAction,
    SafetyChain,
    SafetyConfig,
    build_actions,
    effective_autonomy,
    validate_plan,
)
from chabagan.domain.shared.errors import ApprovalMissing, InvalidTransition, NotFound, ValidationFailed

APPROVER_ROLES = "sre_oncall or platform_engineer"
_REVERSIBILITY_DEFAULT = "operator-edited action; undo by applying the previous values"


def _redraft(action: PlannedAction) -> PlannedAction:
    """The same step, as a fresh draft for a new plan version (no id, no verdicts yet)."""
    return replace(action, id="", verdicts=(), decision="pending", status="proposed")


class Clock(Protocol):
    def now(self, run_id: str | None = None) -> datetime: ...


@dataclass(frozen=True)
class TargetFacts:
    last_change: LastChange | None = None
    controllers: list[Controller] = field(default_factory=list)
    human_principals: frozenset[str] = field(default_factory=frozenset)


class GuardFacts(Protocol):
    """Facts about an action's target (from Yeaser's change events and platform context)."""

    def facts(self, run_id: str, action: PlannedAction) -> TargetFacts: ...


class NoFacts:
    def facts(self, run_id: str, action: PlannedAction) -> TargetFacts:
        return TargetFacts()


@dataclass(frozen=True)
class AutonomyPolicy:
    """From agent.yaml `autonomy:` (default, per_action, kill_switch)."""

    default: AutonomyLevel = AutonomyLevel.L1
    per_action: Mapping[str, AutonomyLevel] = field(default_factory=dict)
    kill_switch: bool = False

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> AutonomyPolicy:
        return cls(
            default=AutonomyLevel(raw.get("default", "L1")),
            per_action={k: AutonomyLevel(v) for k, v in (raw.get("per_action") or {}).items()},
            kill_switch=bool(raw.get("kill_switch", False)),
        )

    def level(self, action_type: str, incident_override: str | None) -> AutonomyLevel:
        return effective_autonomy(
            per_action=self.per_action.get(action_type),
            incident_override=AutonomyLevel(incident_override) if incident_override else None,
            global_default=self.default,
            kill_switch=self.kill_switch,
        )


def _utc_now() -> datetime:
    return datetime.now(UTC)


class PlanService:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        clock: Clock,
        config: SafetyConfig,
        autonomy: AutonomyPolicy,
        facts: GuardFacts | None = None,
        approval_timeout_minutes: int = 10,
        wall_clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.uow_factory = uow_factory
        self._clock = clock
        self._config = config
        self._chain = SafetyChain.from_config(config)
        self._autonomy = autonomy
        self._facts = facts or NoFacts()
        self._timeout = timedelta(minutes=approval_timeout_minutes)
        self._wall = wall_clock

    # ---------- reads ----------

    def get(self, plan_id: str) -> Plan:
        with self.uow_factory() as uow:
            plan = uow.plans.get(plan_id)
        if plan is None:
            raise NotFound("plan", plan_id)
        return plan

    def for_incident(self, incident_id: str) -> list[Plan]:
        with self.uow_factory() as uow:
            if uow.projection.get(incident_id) is None:
                raise NotFound("incident", incident_id)
            return uow.plans.for_incident(incident_id)

    # ---------- helpers ----------

    @staticmethod
    def _load(uow: UnitOfWork, incident_id: str) -> tuple[Incident, int]:
        history = uow.events.load(incident_id)
        if not history:
            raise NotFound("incident", incident_id)
        incident = Incident.from_history(history)
        return incident, incident.version

    @staticmethod
    def _save(uow: UnitOfWork, incident: Incident, saved_version: int) -> None:
        if incident.pending_events:
            uow.events.append(incident.id, list(incident.pending_events), expected_version=saved_version)
            uow.projection.update(incident)

    def _evaluate(
        self, uow: UnitOfWork, incident: Incident, action: PlannedAction, plan_id: str
    ) -> PlannedAction:
        row = uow.projection.get(incident.id) or {}
        facts = self._facts.facts(incident.run_id, action)
        approvals = [
            Approval(actor=r.actor, role=r.role, args_hash=r.args_hash, decision=r.decision)
            for r in uow.plans.approvals(plan_id)
            if r.action_id == action.id
        ]
        ctx = GuardContext(
            now=self._clock.now(incident.run_id),
            config=self._config,
            last_change=facts.last_change,
            controllers=facts.controllers,
            autonomy=self._autonomy.level(action.type, row.get("autonomy_override")),
            approvals=approvals,
            human_principals=facts.human_principals,
        )
        return self._chain.evaluate(action, ctx)

    def _act_on_primary(self, uow: UnitOfWork, incident: Incident, plan: Plan, by: Stamp) -> Plan:
        primary = plan.primary
        if primary.decision == "refuse":
            refusal = next(v for v in primary.verdicts if v.outcome == "refuse")
            incident.escalate(reason=f"{refusal.guard} refused {primary.type}: {refusal.reason}", by=by)
            return replace(plan, status="refused")
        if primary.decision == "hold":
            if incident.status.value == "PLANNING":
                incident.request_approval(action_id=primary.id, by=by)
            return replace(plan, status="awaiting_approval", approval_requested_at=self._wall())
        incident.execute_without_approval(action_id=primary.id, autonomy_level="L3", by=by)
        key = f"auto-{plan.id}-{primary.id}"  # one execution per plan step, however often this runs
        execution_id = uow.ids.next("EXE")
        uow.executions.add(
            Execution(
                id=execution_id,
                context_kind="incident",
                context_id=incident.id,
                action_id=primary.id,
                idempotency_key=key,
                request_hash=request_hash(incident.id, {"action_id": primary.id}),
                actor=by.actor,
                status="queued",
                adapter="simulated_cluster",
                queued_at=by.at,
            )
        )
        uow.outbox.enqueue(
            EXECUTE_TOPIC,
            key,
            {
                "execution_id": execution_id,
                "incident_id": incident.id,
                "plan_id": plan.id,
                "action_id": primary.id,
            },
        )
        return replace(plan, status="approved")

    def _with_ids(self, uow: UnitOfWork, actions: list[PlannedAction]) -> list[PlannedAction]:
        return [replace(a, id=uow.ids.next("ACT")) for a in actions]

    # ---------- commands ----------

    def propose(
        self,
        incident_id: str,
        *,
        mechanism: str,
        target: str,
        target_service: str | None,
        changes: list[tuple[str, str, str]],
        remediation_adapter: str = "simulated_cluster",
        missing: list[str] | None = None,
        actor: str,
        role: str,
    ) -> Plan:
        try:
            mech = Mechanism(mechanism)
        except ValueError:
            raise ValidationFailed("mechanism", f"use one of {[m.value for m in Mechanism]}") from None
        with self.uow_factory() as uow:
            incident, saved = self._load(uow, incident_id)
            inp = PlanInput(
                mech, incident.service, target, target_service, changes, remediation_adapter, missing or []
            )
            drafts = build_actions(inp, self._config)
            validate_plan(drafts, symptom_service=incident.service)
            by = Stamp(actor=actor, role=role, at=self._clock.now(incident.run_id))
            plan_id = uow.ids.next("PLAN")
            incident.propose_plan(plan_id=plan_id, by=by)  # INVALID_TRANSITION unless ATTRIBUTED
            actions = [self._evaluate(uow, incident, a, plan_id) for a in self._with_ids(uow, drafts)]
            plan = Plan(plan_id, incident.id, 1, tuple(actions), "proposed", actor, by.at)
            plan = self._act_on_primary(uow, incident, plan, by)
            uow.plans.save(plan)
            self._save(uow, incident, saved)
            return plan

    def decide(
        self,
        plan_id: str,
        action_id: str | None,
        decision: str,
        args_hash: str,
        *,
        actor: str,
        role: str,
        rationale: str,
    ) -> Plan:
        if decision not in ("approved", "rejected", "escalated"):
            raise ValidationFailed("decision", "use approved, rejected or escalated")
        with self.uow_factory() as uow:
            plan = uow.plans.get(plan_id)
            if plan is None:
                raise NotFound("plan", plan_id)
            action = plan.action(action_id)
            if action is None:
                raise NotFound("action", action_id or "")
            incident, saved = self._load(uow, plan.incident_id)
            if plan.status != "awaiting_approval":
                raise InvalidTransition(current=f"plan {plan.status}", attempted=decision)
            if args_hash != action.args_hash:
                raise ApprovalMissing(
                    action.id, approver_role=APPROVER_ROLES, current_status=incident.status.value
                )
            by = Stamp(actor=actor, role=role, at=self._clock.now(incident.run_id))
            uow.plans.add_approval(
                ApprovalRecord(plan.id, action.id, args_hash, decision, actor, role, rationale, by.at)
            )
            if decision == "rejected":
                incident.reject(action_id=action.id, rationale=rationale, by=by)
                plan = replace(plan, status="rejected")
            elif decision == "escalated":
                incident.escalate(reason=rationale or "escalated by approver", by=by)
                plan = replace(plan, status="escalated")
            else:
                evaluated = self._evaluate(uow, incident, action, plan.id)
                plan = plan.with_action(evaluated)
                if evaluated.decision == "refuse":
                    plan = self._act_on_primary(uow, incident, plan, by)
                elif evaluated.decision == "hold":
                    raise ApprovalMissing(
                        action.id, approver_role=APPROVER_ROLES, current_status=incident.status.value
                    )
                else:
                    incident.approve(action_id=action.id, note=rationale, by=by)  # execution: POST /actions
                    plan = replace(plan, status="approved")
            uow.plans.save(plan)
            self._save(uow, incident, saved)
            return plan

    def edit(
        self, plan_id: str, new_actions: list[Mapping[str, Any]], *, actor: str, role: str, rationale: str
    ) -> Plan:
        """An operator edit makes a new plan version (stored with edited_from) that needs a fresh approval."""
        if not rationale.strip():
            raise ValidationFailed("rationale", "an edit needs a rationale")
        with self.uow_factory() as uow:
            old = uow.plans.get(plan_id)
            if old is None:
                raise NotFound("plan", plan_id)
            if old.status not in ("awaiting_approval", "proposed"):
                raise InvalidTransition(current=f"plan {old.status}", attempted="edit")
            incident, saved = self._load(uow, old.incident_id)
            drafts = [
                PlannedAction.draft(
                    order=n,
                    spec=self._config.action(str(raw.get("type", ""))),
                    target=str(raw.get("target", "")),
                    params=dict(raw.get("params") or {}),
                    reversibility=str(raw.get("reversibility") or _REVERSIBILITY_DEFAULT),
                    target_service=raw.get("target_service"),
                )
                for n, raw in enumerate(new_actions, start=1)
            ]
            validate_plan(drafts, symptom_service=incident.service)
            by = Stamp(actor=actor, role=role, at=self._clock.now(incident.run_id))
            new_id = uow.ids.next("PLAN")
            incident.edit_plan(new_plan_id=new_id, rationale=rationale, by=by)
            actions = [self._evaluate(uow, incident, a, new_id) for a in self._with_ids(uow, drafts)]
            plan = Plan(
                new_id,
                incident.id,
                old.version + 1,
                tuple(actions),
                "proposed",
                actor,
                by.at,
                rationale,
                old.id,
            )
            if plan.primary.decision == "refuse":
                plan = self._act_on_primary(uow, incident, plan, by)
            else:  # an edited plan always waits for a fresh human approval
                plan = replace(plan, status="awaiting_approval", approval_requested_at=self._wall())
            uow.plans.save(replace(old, status="superseded"))
            uow.plans.save(plan)
            self._save(uow, incident, saved)
            return plan

    def replan(
        self, incident_id: str, *, symptom_persists: bool, reason: str, actor: str = "planner"
    ) -> Plan | None:
        """After a failed verification (incident back in PLANNING): a new plan version without any
        step already tried (the same revert is never proposed twice). Cause removed but symptom
        persists (M) -> held shed_load on the symptom service. Nothing untried -> ESCALATED."""
        with self.uow_factory() as uow:
            incident, saved = self._load(uow, incident_id)
            if incident.status.value != "PLANNING":
                raise InvalidTransition(current=incident.status.value, attempted="replan")
            plans = uow.plans.for_incident(incident_id)
            tried_ids = {e.action_id for e in uow.executions.for_context(incident_id) if e.status != "queued"}
            tried = {a.args_hash for p in plans for a in p.actions if a.id in tried_ids}
            by = Stamp(actor=actor, role="system", at=self._clock.now(incident.run_id))
            if symptom_persists:
                inp = PlanInput(
                    Mechanism.METASTABLE_STORM,
                    incident.service,
                    f"service/{incident.service}",
                    incident.service,
                    [],
                )
                drafts = build_actions(inp, self._config)
            else:
                drafts = [_redraft(a) for a in (plans[-1].actions if plans else ())]
            remaining = [a for a in drafts if a.args_hash not in tried and a.type != "escalate"]
            if not remaining:
                incident.escalate(reason=f"{reason}; no untried remediation left", by=by)
                for old in plans:
                    if old.status in ("approved", "awaiting_approval", "proposed"):
                        uow.plans.save(replace(old, status="superseded"))
                self._save(uow, incident, saved)
                return None
            keep = remaining + [a for a in drafts if a.type == "escalate"]
            drafts = [a.with_order(n) for n, a in enumerate(keep, start=1)]
            validate_plan(drafts, symptom_service=incident.service)
            new_id = uow.ids.next("PLAN")
            incident.edit_plan(new_plan_id=new_id, rationale=reason, by=by)
            actions = [self._evaluate(uow, incident, a, new_id) for a in self._with_ids(uow, drafts)]
            previous = plans[-1] if plans else None
            plan = Plan(
                new_id,
                incident.id,
                (previous.version + 1) if previous else 1,
                tuple(actions),
                "proposed",
                actor,
                by.at,
                reason,
                previous.id if previous else None,
            )
            plan = self._act_on_primary(uow, incident, plan, by)
            for old in plans:
                if old.status in ("approved", "awaiting_approval", "proposed"):
                    uow.plans.save(replace(old, status="superseded"))
            uow.plans.save(plan)
            self._save(uow, incident, saved)
            return plan

    def expire_approvals(self) -> list[str]:
        """Approval requests older than the timeout escalate the incident (ET-61). Returns the plan ids."""
        now = self._wall()
        with self.uow_factory() as uow:
            due = [
                p.id
                for p in uow.plans.awaiting_approval()
                if p.approval_requested_at and p.approval_requested_at + self._timeout <= now
            ]
        for plan_id in due:
            with self.uow_factory() as uow:
                plan = uow.plans.get(plan_id)
                if plan is None or plan.status != "awaiting_approval":
                    continue
                incident, saved = self._load(uow, plan.incident_id)
                by = Stamp(actor="approval_timer", role="system", at=self._clock.now(incident.run_id))
                if incident.status.value == "AWAITING_APPROVAL":
                    incident.time_out_approval(action_id=plan.primary.id, by=by)
                uow.plans.save(replace(plan, status="timed_out"))
                self._save(uow, incident, saved)
        return due
