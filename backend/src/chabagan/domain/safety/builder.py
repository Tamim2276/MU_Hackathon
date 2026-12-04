"""Plan builder: mechanism -> ordered actions (plan catalogue, section 4.11).

Actions are sorted least -> most invasive on the recovery ladder, so the 4.11 validator
rule always holds (the catalogue lists "revert attempts, circuit_break_route" for
retries; the ladder puts circuit_break first).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from chabagan.domain.safety.catalogue import SafetyConfig
from chabagan.domain.safety.plan import PlannedAction
from chabagan.domain.shared.errors import ValidationFailed


class Mechanism(StrEnum):
    POOL_LIMIT_LOWERED = "pool_limit_lowered"
    CANARY_FAILING = "canary_failing"
    LIMITER_TIGHTENED = "limiter_tightened"
    RETRIES_AMPLIFIED = "retries_amplified"
    POD_CRASH_LOOP = "pod_crash_loop"
    OUTLIER_SETTINGS = "outlier_settings"
    METASTABLE_STORM = "metastable_storm"
    DEPENDENCY_SATURATION = "dependency_saturation"
    FLAG_CONFIGMAP = "flag_configmap"
    GRAY_FAILURE = "gray_failure"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


@dataclass(frozen=True)
class PlanInput:
    mechanism: Mechanism
    service: str  # the service showing the symptom
    target: str  # e.g. "DestinationRule/ledger-service"
    target_service: str | None
    changes: list[tuple[str, str, str]]  # (field, previous, current) of the attributed change
    remediation_adapter: str = "simulated_cluster"  # or "git_pr"
    missing: list[str] = field(default_factory=list)


_REVERSIBILITY = {
    "circuit_break_route": "remove the route breaker to undo",
    "shed_load": "remove the route limiter to undo",
    "fall_back": "switch the degraded mode off to undo",
    "quarantine_pod": "partly: put the pod back in rotation; requests it was serving are lost",
    "quarantine_subset": "partly: restore the subset weight; requests it was serving are lost",
    "restart_pod": "not reversible: the pod's in-memory state is lost",
    "escalate": "no change to the system",
}

# mechanism -> (action type or "revert", params) before sorting; "to" names who an escalation goes to
_CATALOGUE: dict[Mechanism, list[tuple[str, dict[str, Any]]]] = {
    Mechanism.POOL_LIMIT_LOWERED: [("revert", {}), ("escalate", {"to": "service owner"})],
    Mechanism.CANARY_FAILING: [
        ("quarantine_subset", {"subset": "canary", "weight": 0}),
        ("escalate", {"to": "service owner"}),
    ],
    Mechanism.LIMITER_TIGHTENED: [
        ("revert", {}),
        ("escalate", {"to": "service owner", "report": "shed rate"}),
    ],
    Mechanism.RETRIES_AMPLIFIED: [
        ("revert", {}),
        ("circuit_break_route", {}),
        ("escalate", {"to": "upstream owner"}),
    ],
    Mechanism.POD_CRASH_LOOP: [("quarantine_pod", {}), ("escalate", {"to": "service owner"})],
    Mechanism.OUTLIER_SETTINGS: [("revert", {}), ("escalate", {"to": "service owner"})],
    Mechanism.METASTABLE_STORM: [("shed_load", {}), ("escalate", {"to": "service owner"})],
    Mechanism.DEPENDENCY_SATURATION: [("fall_back", {}), ("escalate", {"to": "upstream owner"})],
    Mechanism.FLAG_CONFIGMAP: [("revert", {}), ("escalate", {"to": "service owner"})],
    Mechanism.GRAY_FAILURE: [
        ("quarantine_pod", {"selector": "slow pods"}),
        ("escalate", {"to": "service owner"}),
    ],
    Mechanism.INSUFFICIENT_EVIDENCE: [("escalate", {"to": "service owner"})],
}


def _revert(inp: PlanInput, config: SafetyConfig, order: int) -> PlannedAction:
    if not inp.changes:
        raise ValidationFailed("changes", "a revert needs the attributed field changes")
    action_type = "set_field" if inp.remediation_adapter == "simulated_cluster" else "open_revert_pr"
    fields = {f: previous for f, previous, _ in inp.changes}
    undo = ", ".join(f"{f.rsplit('.', 1)[-1]}={current}" for f, _, current in inp.changes)
    return PlannedAction.draft(
        order=order,
        spec=config.action(action_type),
        target=inp.target,
        params={"fields": fields},
        reversibility=f"compensation re-applies {undo}",
        target_service=inp.target_service,
    )


def build_actions(inp: PlanInput, config: SafetyConfig) -> list[PlannedAction]:
    drafts: list[PlannedAction] = []
    for n, (kind, params) in enumerate(_CATALOGUE[inp.mechanism], start=1):
        if kind == "revert":
            drafts.append(_revert(inp, config, n))
            continue
        if kind == "escalate":
            params = dict(params)
            if inp.mechanism is Mechanism.INSUFFICIENT_EVIDENCE:
                params = {"missing": list(inp.missing), **params}
            drafts.append(
                PlannedAction.draft(
                    order=n,
                    spec=config.action("escalate"),
                    target=f"service/{inp.service}",
                    params=params,
                    reversibility=_REVERSIBILITY["escalate"],
                    blast_services=[],
                )
            )
            continue
        drafts.append(
            PlannedAction.draft(
                order=n,
                spec=config.action(kind),
                target=inp.target,
                params=params,
                reversibility=_REVERSIBILITY[kind],
                target_service=inp.target_service,
            )
        )
    ordered = sorted(drafts, key=lambda a: (a.ladder_level is None, a.ladder_level, a.order))
    return [a.with_order(i) for i, a in enumerate(ordered, start=1)]
