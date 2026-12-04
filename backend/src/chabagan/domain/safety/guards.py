"""The nine guards of the safety chain (plan 4.11). One class per guard; adding one changes no other."""

from __future__ import annotations

import re
from typing import Any, ClassVar

from chabagan.domain.safety.context import GuardContext, principal_kind
from chabagan.domain.safety.levels import AutonomyLevel, IdempotencyClass
from chabagan.domain.safety.plan import PlannedAction, Verdict

REVERT_TYPES = frozenset({"set_field", "open_revert_pr"})
NEEDS_SYNC = frozenset({"open_revert_pr"})


class Guard:
    name: ClassVar[str]

    def __init__(self, config_pattern: str = "") -> None:
        self.config_pattern = config_pattern

    def check(self, action: PlannedAction, ctx: GuardContext) -> Verdict:
        raise NotImplementedError

    def passed(self, reason: str) -> Verdict:
        return Verdict(self.name, "pass", reason)

    def hold(self, reason: str, **facts: Any) -> Verdict:
        return Verdict(self.name, "hold", reason, facts)

    def refuse(self, reason: str) -> Verdict:
        return Verdict(self.name, "refuse", reason)


def _minutes(seconds: float) -> int:
    return int(seconds // 60)


class HumanRecency(Guard):
    name = "human_recency"

    def check(self, action: PlannedAction, ctx: GuardContext) -> Verdict:
        change = ctx.last_change
        if change is None:
            return self.passed("no recorded change to the target")
        kind = (
            "human"
            if change.author in ctx.human_principals
            else (change.author_kind or principal_kind(change.author))
        )
        age = (ctx.now - change.changed_at).total_seconds()
        limit = ctx.config.human_change_hold_minutes
        if kind == "unknown":
            return self.hold(f"author '{change.author}' is not a known principal; hold for human review")
        if kind != "human":
            return self.passed(f"last change by {change.author} ({kind}), not a person")
        if age < limit * 60:
            return self.hold(
                f"{change.author} (human) changed it {_minutes(age)} min ago (< {limit} min); "
                "it may be deliberate",
                principal=change.author,
                changed_at=change.changed_at.isoformat(),
            )
        return self.passed(f"{change.author} (human) changed it {_minutes(age)} min ago (>= {limit} min)")


class EmergencyRecord(Guard):
    name = "emergency_record"

    def check(self, action: PlannedAction, ctx: GuardContext) -> Verdict:
        change = ctx.last_change
        if change is None:
            return self.passed("no recorded change to the target")
        worse = "deliberate mitigation; reverting may make it worse"
        if re.search(self.config_pattern or ctx.config.emergency_pattern, change.message):
            return self.hold(f"commit message matches the emergency pattern: {worse}")
        if change.is_emergency:
            return self.hold(f"change is marked as an emergency: {worse}")
        if change.change_record:
            return self.hold(f"change has change record {change.change_record}: {worse}")
        if "hotfix" in change.message.lower():
            return self.passed("'hotfix' in the message is only a hint, not an emergency record")
        return self.passed("no emergency record")


class SelfHealOwner(Guard):
    name = "self_heal_owner"

    def check(self, action: PlannedAction, ctx: GuardContext) -> Verdict:
        if not action.out_of_band:
            return self.passed("action changes Git desired state, not the live cluster")
        for c in ctx.controllers:
            if not c.owns_target or c.deny_window_active(ctx.now):
                continue
            if c.kind == "argocd" and c.self_heal:
                return self.refuse(
                    f"Argo CD app {c.name} self-heal reverts out-of-band changes within "
                    f"{c.revert_within_seconds or 0} s; change Git instead"
                )
            if c.kind == "flux" and c.interval_seconds:
                return self.refuse(
                    f"Flux {c.name} reconciles every {_minutes(c.interval_seconds)} min and would revert "
                    f"this out-of-band change within {_minutes(c.interval_seconds)} min; change Git instead"
                )
        return self.passed("no self-healing controller would revert this change")


class SyncWindow(Guard):
    name = "sync_window"

    def check(self, action: PlannedAction, ctx: GuardContext) -> Verdict:
        if action.type not in NEEDS_SYNC:
            return self.passed("action needs no GitOps sync")
        for c in ctx.controllers:
            if c.owns_target and c.deny_window_active(ctx.now):
                return self.hold(
                    f"{c.name} is in a deny sync window; sync deferred to window end {c.deny_window_ends}"
                )
        return self.passed("no deny sync window active")


class Idempotency(Guard):
    name = "idempotency"

    def check(self, action: PlannedAction, ctx: GuardContext) -> Verdict:
        if not action.allowlisted:
            return self.refuse(f"{action.type} is not on the allowlist (treated as irreversible)")
        if action.idempotency_class is not IdempotencyClass.IDEMPOTENT:
            return self.hold(f"{action.type} is {action.idempotency_class.value}; a human must approve it")
        if action.reversible == "no":
            return self.hold(f"{action.type} cannot be undone; a human must approve it")
        return self.passed(f"{action.type} is idempotent and reversible ({action.reversible})")


class BlastRadius(Guard):
    name = "blast_radius"

    def check(self, action: PlannedAction, ctx: GuardContext) -> Verdict:
        services = list(action.blast_radius.get("services", []))
        limit = ctx.config.max_blast_radius_services
        if len(services) > limit:
            return self.hold(f"touches {len(services)} services ({', '.join(services)}); limit is {limit}")
        return self.passed(f"touches {len(services)} service(s); limit is {limit}")


class ValueSanity(Guard):
    name = "value_sanity"

    def check(self, action: PlannedAction, ctx: GuardContext) -> Verdict:
        if action.type not in REVERT_TYPES:
            return self.passed("action sets no field values")
        for field_name, value in dict(action.params.get("fields", {})).items():
            rule = ctx.config.value_rules.get(field_name)
            if not rule:
                continue
            short = field_name.rsplit(".", 1)[-1]
            try:
                number = float(value)
            except (TypeError, ValueError):
                return self.refuse(f"{short} = '{value}' is not a number")
            if "min" in rule and number < rule["min"]:
                return self.refuse(
                    f"setting {short} to {value} is below the minimum {rule['min']}; it would block traffic"
                )
            if "max" in rule and number > rule["max"]:
                return self.refuse(f"setting {short} to {value} is above the maximum {rule['max']}")
        return self.passed("target values are valid")


class Autonomy(Guard):
    name = "autonomy"

    def check(self, action: PlannedAction, ctx: GuardContext) -> Verdict:
        level = ctx.autonomy
        if level is AutonomyLevel.L0:
            return self.refuse("autonomy is L0 (observe only, or kill switch on)")
        if level < AutonomyLevel.L3:
            return self.hold(f"autonomy {level.value}: a human must approve before execution")
        if action.required_autonomy is not AutonomyLevel.L3:
            needed = action.required_autonomy.value if action.required_autonomy else "none"
            return self.hold(f"{action.type} is catalogued at {needed}; it never runs without a human")
        return self.passed("L3: idempotent, reversible, allowlisted action may run and report")


class ApprovalGuard(Guard):
    name = "approval"

    def check(self, action: PlannedAction, ctx: GuardContext) -> Verdict:
        if not any(v.outcome == "hold" for v in action.verdicts):
            return self.passed("no hold to approve")
        for a in ctx.approvals:
            if a.decision == "approved" and a.args_hash == action.args_hash and a.by_named_human:
                return self.passed(f"approved by {a.actor} ({a.role}) for this exact action and arguments")
        return self.hold("needs approval by a named human for this exact action and arguments hash")


GUARDS: dict[str, type[Guard]] = {
    g.name: g
    for g in (
        HumanRecency,
        EmergencyRecord,
        SelfHealOwner,
        SyncWindow,
        Idempotency,
        BlastRadius,
        ValueSanity,
        Autonomy,
        ApprovalGuard,
    )
}
