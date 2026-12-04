"""Action catalogue and safety settings, built from the mapping in config/safety.yaml (plan 4.11, 4.19)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from chabagan.domain.safety.levels import AutonomyLevel, IdempotencyClass, LadderLevel
from chabagan.domain.shared.errors import ValidationFailed

_REVERSIBLE = {True: "yes", False: "no", "partly": "partly", None: "n/a"}


@dataclass(frozen=True)
class ActionSpec:
    type: str
    ladder_level: LadderLevel | None
    idempotency_class: IdempotencyClass
    reversible: str  # "yes" | "no" | "partly" | "n/a"
    default_autonomy: AutonomyLevel | None
    out_of_band: bool
    allowlisted: bool = True


def _not_allowlisted(action_type: str) -> ActionSpec:
    """Anything not in the catalogue counts as irreversible and is never allowed (4.11)."""
    return ActionSpec(
        type=action_type,
        ladder_level=None,
        idempotency_class=IdempotencyClass.IRREVERSIBLE,
        reversible="no",
        default_autonomy=None,
        out_of_band=True,
        allowlisted=False,
    )


def _enum(kind: type, value: Any, where: str) -> Any:
    try:
        return kind(value)
    except ValueError:
        raise ValidationFailed(where, f"'{value}' is not one of {[m.value for m in kind]}") from None


def _spec(name: str, raw: Mapping[str, Any]) -> ActionSpec:
    where = f"actions.{name}"
    reversible = raw.get("reversible")
    if reversible not in _REVERSIBLE:
        raise ValidationFailed(f"{where}.reversible", "use true, false, partly or null")
    return ActionSpec(
        type=name,
        ladder_level=_enum(LadderLevel, raw.get("ladder_level"), f"{where}.ladder_level"),
        idempotency_class=_enum(IdempotencyClass, raw.get("idempotency_class"), f"{where}.idempotency_class"),
        reversible=_REVERSIBLE[reversible],
        default_autonomy=_enum(AutonomyLevel, raw.get("default_autonomy"), f"{where}.default_autonomy"),
        out_of_band=bool(raw.get("out_of_band", False)),
    )


@dataclass(frozen=True)
class SafetyConfig:
    human_change_hold_minutes: int = 30
    emergency_pattern: str = "^EMERGENCY-"
    max_blast_radius_services: int = 1
    max_remediation_attempts: int = 2
    verification: Mapping[str, Any] = field(default_factory=dict)  # hold_ticks, tick_seconds, ...
    guards: tuple[str, ...] = ()
    value_rules: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    actions: Mapping[str, ActionSpec] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> SafetyConfig:
        actions = {name: _spec(name, spec or {}) for name, spec in (raw.get("actions") or {}).items()}
        return cls(
            human_change_hold_minutes=int(raw.get("human_change_hold_minutes", 30)),
            emergency_pattern=str(raw.get("emergency_pattern", "^EMERGENCY-")),
            max_blast_radius_services=int((raw.get("max_blast_radius") or {}).get("services", 1)),
            max_remediation_attempts=int(raw.get("max_remediation_attempts", 2)),
            verification=dict(raw.get("verification") or {}),
            guards=tuple(raw.get("guards") or ()),
            value_rules={k: dict(v) for k, v in (raw.get("value_rules") or {}).items()},
            actions=actions,
        )

    def allowlisted(self, action_type: str) -> bool:
        return action_type in self.actions

    def action(self, action_type: str) -> ActionSpec:
        return self.actions.get(action_type) or _not_allowlisted(action_type)
