"""R3 S1: recovery ladder, action catalogue from safety.yaml, plan builder, plan validator (ET-47, ET-50)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from chabagan.domain.safety import (
    ActionSpec,
    AutonomyLevel,
    IdempotencyClass,
    LadderLevel,
    Mechanism,
    PlanInput,
    PlannedAction,
    SafetyConfig,
    args_hash,
    build_actions,
    plan_problems,
    validate_plan,
)
from chabagan.domain.shared.errors import ValidationFailed

SAFETY_YAML = Path(__file__).resolve().parents[4] / "config" / "safety.yaml"


@pytest.fixture(scope="module")
def config() -> SafetyConfig:
    return SafetyConfig.from_mapping(yaml.safe_load(SAFETY_YAML.read_text()))


def pool_input(adapter: str = "simulated_cluster", **overrides: object) -> PlanInput:
    values: dict = {
        "mechanism": Mechanism.POOL_LIMIT_LOWERED,
        "service": "payments-api",
        "target": "DestinationRule/ledger-service",
        "target_service": "ledger-service",
        "changes": [
            ("trafficPolicy.connectionPool.tcp.maxConnections", "200", "20"),
            ("trafficPolicy.connectionPool.http.http1MaxPendingRequests", "1024", "10"),
        ],
        "remediation_adapter": adapter,
    }
    values.update(overrides)
    return PlanInput(**values)


# ---------- ladder ----------


def test_ladder_order_matches_section_4_5() -> None:
    names = [level.value for level in sorted(LadderLevel)]
    assert names == [
        "retry_with_backoff",
        "refresh",
        "circuit_break",
        "fall_back",
        "roll_back",
        "quarantine",
        "escalate",
    ]
    assert LadderLevel.REFRESH < LadderLevel.ROLL_BACK < LadderLevel.ESCALATE


def test_autonomy_levels_compare() -> None:
    assert AutonomyLevel.L0 < AutonomyLevel.L1 < AutonomyLevel.L2 < AutonomyLevel.L3
    assert AutonomyLevel("L2") is AutonomyLevel.L2


# ---------- catalogue from the real safety.yaml ----------


def test_real_safety_yaml_loads(config: SafetyConfig) -> None:
    assert config.human_change_hold_minutes == 30
    assert config.emergency_pattern == "^EMERGENCY-"
    assert config.max_blast_radius_services == 1
    assert config.max_remediation_attempts == 2
    assert config.guards[0] == "human_recency" and config.guards[-1] == "approval"
    assert config.value_rules["trafficPolicy.connectionPool.tcp.maxConnections"] == {"min": 1}


def test_catalogue_entries_match_section_4_11(config: SafetyConfig) -> None:
    set_field = config.action("set_field")
    assert (set_field.ladder_level, set_field.idempotency_class, set_field.reversible) == (
        LadderLevel.ROLL_BACK,
        IdempotencyClass.IDEMPOTENT,
        "yes",
    )
    assert set_field.default_autonomy is AutonomyLevel.L2 and set_field.out_of_band is True
    assert config.action("open_revert_pr").default_autonomy is AutonomyLevel.L1
    assert config.action("open_revert_pr").out_of_band is False
    restart = config.action("restart_pod")
    assert (restart.idempotency_class, restart.reversible) == (IdempotencyClass.NON_IDEMPOTENT, "no")
    assert config.action("quarantine_pod").reversible == "partly"
    assert config.action("escalate").reversible == "n/a"


def test_et47_unlisted_action_is_irreversible_and_not_allowlisted(config: SafetyConfig) -> None:
    assert not config.allowlisted("kubectl_delete_namespace")
    spec = config.action("kubectl_delete_namespace")
    assert spec.allowlisted is False
    assert (spec.idempotency_class, spec.reversible) == (IdempotencyClass.IRREVERSIBLE, "no")


def test_bad_catalogue_entry_names_the_field() -> None:
    with pytest.raises(ValidationFailed) as info:
        SafetyConfig.from_mapping({"actions": {"x": {"ladder_level": "teleport"}}})
    assert "actions.x.ladder_level" in info.value.message


# ---------- args hash ----------


def test_args_hash_is_stable_and_order_independent() -> None:
    a = args_hash("set_field", "DestinationRule/x", {"fields": {"a": "1", "b": "2"}})
    b = args_hash("set_field", "DestinationRule/x", {"fields": {"b": "2", "a": "1"}})
    c = args_hash("set_field", "DestinationRule/x", {"fields": {"a": "1", "b": "3"}})
    assert a == b != c
    assert a.startswith("sha256:")


# ---------- plan builder ----------


def test_pool_limit_simulated_cluster_reverts_both_fields_then_escalates(config: SafetyConfig) -> None:
    actions = build_actions(pool_input(), config)
    assert [a.type for a in actions] == ["set_field", "escalate"]
    revert = actions[0]
    assert revert.params == {
        "fields": {
            "trafficPolicy.connectionPool.tcp.maxConnections": "200",
            "trafficPolicy.connectionPool.http.http1MaxPendingRequests": "1024",
        }
    }
    assert revert.target == "DestinationRule/ledger-service"
    assert revert.ladder_level is LadderLevel.ROLL_BACK and revert.out_of_band is True
    assert revert.required_autonomy is AutonomyLevel.L2
    assert "20" in revert.reversibility and "10" in revert.reversibility
    assert revert.args_hash == args_hash("set_field", revert.target, revert.params)
    assert [a.order for a in actions] == [1, 2]


def test_pool_limit_git_path_opens_a_revert_pr(config: SafetyConfig) -> None:
    actions = build_actions(pool_input(adapter="git_pr"), config)
    assert [a.type for a in actions] == ["open_revert_pr", "escalate"]
    assert actions[0].out_of_band is False


@pytest.mark.parametrize(
    ("mechanism", "types"),
    [
        (Mechanism.CANARY_FAILING, ["quarantine_subset", "escalate"]),
        (Mechanism.LIMITER_TIGHTENED, ["set_field", "escalate"]),
        (Mechanism.RETRIES_AMPLIFIED, ["circuit_break_route", "set_field", "escalate"]),
        (Mechanism.POD_CRASH_LOOP, ["quarantine_pod", "escalate"]),
        (Mechanism.OUTLIER_SETTINGS, ["set_field", "escalate"]),
        (Mechanism.METASTABLE_STORM, ["shed_load", "escalate"]),
        (Mechanism.DEPENDENCY_SATURATION, ["fall_back", "escalate"]),
        (Mechanism.FLAG_CONFIGMAP, ["set_field", "escalate"]),
        (Mechanism.GRAY_FAILURE, ["quarantine_pod", "escalate"]),
        (Mechanism.INSUFFICIENT_EVIDENCE, ["escalate"]),
    ],
)
def test_plan_catalogue_per_mechanism(config: SafetyConfig, mechanism: Mechanism, types: list[str]) -> None:
    actions = build_actions(pool_input(mechanism=mechanism), config)
    assert [a.type for a in actions] == types
    assert validate_plan(actions, symptom_service="payments-api") is None


def test_insufficient_evidence_escalates_with_the_missing_list(config: SafetyConfig) -> None:
    actions = build_actions(
        pool_input(mechanism=Mechanism.INSUFFICIENT_EVIDENCE, changes=[], missing=["spans", "revisions"]),
        config,
    )
    assert actions[0].params == {"missing": ["spans", "revisions"], "to": "service owner"}


def test_revert_without_changes_is_a_validation_error(config: SafetyConfig) -> None:
    with pytest.raises(ValidationFailed) as info:
        build_actions(pool_input(changes=[]), config)
    assert info.value.context["field"] == "changes"


# ---------- plan validator (ET-50) ----------


def _action(
    order: int, type_: str, config: SafetyConfig, target: str = "Deployment/x", **kw: object
) -> PlannedAction:
    spec: ActionSpec = config.action(type_)
    return PlannedAction.draft(order=order, spec=spec, target=target, params={}, reversibility="note", **kw)


def test_et50_first_step_restarting_the_symptom_service_is_rejected(config: SafetyConfig) -> None:
    actions = [
        _action(1, "restart_pod", config, target="Deployment/payments-api", target_service="payments-api"),
        _action(2, "escalate", config),
    ]
    problems = plan_problems(actions, symptom_service="payments-api")
    assert any("restart" in p for p in problems)
    with pytest.raises(ValidationFailed):
        validate_plan(actions, symptom_service="payments-api")


def test_et50_every_action_needs_a_reversibility_note(config: SafetyConfig) -> None:
    actions = [_action(1, "set_field", config), _action(2, "escalate", config)]
    actions[0] = actions[0].with_reversibility("")
    assert any("reversibility" in p for p in plan_problems(actions, symptom_service="payments-api"))


def test_et50_actions_go_from_least_to_most_invasive(config: SafetyConfig) -> None:
    actions = [_action(1, "quarantine_pod", config), _action(2, "refresh", config)]
    assert any("invasive" in p for p in plan_problems(actions, symptom_service="payments-api"))


def test_plan_with_unlisted_action_is_rejected(config: SafetyConfig) -> None:
    actions = [_action(1, "kubectl_delete_namespace", config)]
    assert any("allowlist" in p for p in plan_problems(actions, symptom_service="payments-api"))


def test_empty_plan_is_rejected() -> None:
    assert plan_problems([], symptom_service="payments-api") == ["a plan needs at least one action"]
