"""R3 S2: the safety chain (plan 4.11) — ET-42…ET-49, verdict aggregation, autonomy policy."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from chabagan.domain.safety import (
    GUARDS,
    Approval,
    AutonomyLevel,
    Controller,
    Guard,
    GuardContext,
    LastChange,
    Mechanism,
    PlanInput,
    PlannedAction,
    SafetyChain,
    SafetyConfig,
    Verdict,
    build_actions,
    effective_autonomy,
    principal_kind,
)
from chabagan.domain.shared.errors import ValidationFailed

SAFETY_YAML = Path(__file__).resolve().parents[4] / "config" / "safety.yaml"
NOW = datetime(2026, 12, 2, 20, 5, tzinfo=UTC)
L = AutonomyLevel


@pytest.fixture(scope="module")
def config() -> SafetyConfig:
    return SafetyConfig.from_mapping(yaml.safe_load(SAFETY_YAML.read_text()))


@pytest.fixture(scope="module")
def chain(config: SafetyConfig) -> SafetyChain:
    return SafetyChain.from_config(config)


def revert(config: SafetyConfig, previous: str = "200", adapter: str = "simulated_cluster") -> PlannedAction:
    inp = PlanInput(
        mechanism=Mechanism.POOL_LIMIT_LOWERED,
        service="payments-api",
        target="DestinationRule/ledger-service",
        target_service="ledger-service",
        changes=[("trafficPolicy.connectionPool.tcp.maxConnections", previous, "20")],
        remediation_adapter=adapter,
    )
    return build_actions(inp, config)[0]


def change(minutes_ago: float, author: str = "dev@company.example", kind: str | None = "human", **kw: object):
    return LastChange(
        author=author,
        author_kind=kind,
        changed_at=NOW - timedelta(minutes=minutes_ago),
        message=str(kw.pop("message", "tune pool")),
        **kw,
    )


def ctx(config: SafetyConfig, **overrides: object) -> GuardContext:
    values: dict = {
        "now": NOW,
        "config": config,
        "last_change": None,
        "controllers": [],
        "autonomy": L.L3,
        "approvals": [],
    }
    values.update(overrides)
    return GuardContext(**values)


def verdict(action: PlannedAction, guard: str) -> Verdict:
    return next(v for v in action.verdicts if v.guard == guard)


# ---------- chain shape ----------


def test_chain_runs_all_nine_guards_in_config_order(chain: SafetyChain, config: SafetyConfig) -> None:
    result = chain.evaluate(revert(config), ctx(config))
    assert [v.guard for v in result.verdicts] == list(config.guards)
    assert len(result.verdicts) == 9


def test_unknown_guard_name_in_config_is_rejected(config: SafetyConfig) -> None:
    with pytest.raises(ValidationFailed) as info:
        SafetyChain.from_config(replace(config, guards=("human_recency", "teleport")))
    assert info.value.context["field"] == "guards"


def test_et48_new_guard_needs_no_change_to_existing_guards(config: SafetyConfig) -> None:
    class AlwaysHold(Guard):
        name = "dummy"

        def check(self, action: PlannedAction, ctx: GuardContext) -> Verdict:
            return self.hold("dummy guard always holds")

    registry = {**GUARDS, "dummy": AlwaysHold}
    chain = SafetyChain.from_config(
        replace(config, guards=(*config.guards[:-1], "dummy", "approval")), registry
    )
    result = chain.evaluate(revert(config), ctx(config))
    assert verdict(result, "dummy").outcome == "hold"
    assert result.decision == "hold"


# ---------- 1 human_recency (ET-42, ET-43) ----------


def test_et42_human_recency_boundary(chain: SafetyChain, config: SafetyConfig) -> None:
    held = chain.evaluate(revert(config), ctx(config, last_change=change(29 + 59 / 60)))
    passed = chain.evaluate(revert(config), ctx(config, last_change=change(30 + 1 / 60)))
    assert verdict(held, "human_recency").outcome == "hold"
    assert "29 min" in verdict(held, "human_recency").reason
    assert verdict(passed, "human_recency").outcome == "pass"


@pytest.mark.parametrize(
    ("author", "expected"),
    [
        ("ci-bot@kolapata.example", "bot"),
        ("renovate[bot]", "bot"),
        ("system:serviceaccount:argocd:argocd-application-controller", "service_account"),
        ("unknown <dev@laptop.local>", "unknown"),
        ("farhana.akter@kolapata.example", "human"),
        ("", "unknown"),
    ],
)
def test_et43_principal_kinds(author: str, expected: str) -> None:
    assert principal_kind(author) == expected


def test_et43_bots_pass_and_unknown_holds_for_review(chain: SafetyChain, config: SafetyConfig) -> None:
    bot = chain.evaluate(revert(config), ctx(config, last_change=change(2, "renovate[bot]", kind=None)))
    unknown = chain.evaluate(
        revert(config), ctx(config, last_change=change(90, "unknown <dev@laptop.local>", None))
    )
    assert verdict(bot, "human_recency").outcome == "pass"
    assert verdict(unknown, "human_recency").outcome == "hold"
    assert "review" in verdict(unknown, "human_recency").reason


def test_listed_human_principals_count_as_human(chain: SafetyChain, config: SafetyConfig) -> None:
    c = change(5, "tanvir.ahmed", kind=None)
    result = chain.evaluate(
        revert(config), ctx(config, last_change=c, human_principals=frozenset({"tanvir.ahmed"}))
    )
    assert verdict(result, "human_recency").outcome == "hold"


# ---------- 2 emergency_record (ET-44) ----------


def test_et44_emergency_pattern_from_config(chain: SafetyChain, config: SafetyConfig) -> None:
    emergency = change(60, message="EMERGENCY-1142 raise pending limit during incident")
    result = chain.evaluate(revert(config), ctx(config, last_change=emergency))
    assert verdict(result, "emergency_record").outcome == "hold"
    assert "reverting may make it worse" in verdict(result, "emergency_record").reason


def test_et44_hotfix_is_only_a_hint(chain: SafetyChain, config: SafetyConfig) -> None:
    result = chain.evaluate(revert(config), ctx(config, last_change=change(60, message="hotfix: cap pool")))
    assert verdict(result, "emergency_record").outcome == "pass"
    assert "hint" in verdict(result, "emergency_record").reason


def test_et44_is_emergency_flag_or_change_record_holds(chain: SafetyChain, config: SafetyConfig) -> None:
    flag = chain.evaluate(revert(config), ctx(config, last_change=change(60, is_emergency=True)))
    record = chain.evaluate(revert(config), ctx(config, last_change=change(60, change_record="CHG-7781")))
    assert verdict(flag, "emergency_record").outcome == "hold"
    assert verdict(record, "emergency_record").outcome == "hold"


def test_emergency_pattern_is_read_from_config(config: SafetyConfig) -> None:
    chain = SafetyChain.from_config(replace(config, emergency_pattern="^SEV0-"))
    result = chain.evaluate(revert(config), ctx(config, last_change=change(60, message="SEV0-9 cap")))
    assert verdict(result, "emergency_record").outcome == "hold"


# ---------- 3 self_heal_owner, 4 sync_window (ET-45, ET-46) ----------


def argocd(**kw: object) -> Controller:
    values: dict = {
        "name": "payments-mesh",
        "kind": "argocd",
        "owns_target": True,
        "self_heal": True,
        "revert_within_seconds": 30,
    }
    values.update(kw)
    return Controller(**values)


def test_et45_out_of_band_on_argocd_self_heal_is_refused_naming_controller(
    chain: SafetyChain, config: SafetyConfig
) -> None:
    result = chain.evaluate(revert(config), ctx(config, controllers=[argocd()]))
    v = verdict(result, "self_heal_owner")
    assert v.outcome == "refuse"
    assert "payments-mesh" in v.reason and "30 s" in v.reason
    assert result.decision == "refuse"


def test_et45_git_pr_passes_self_heal(chain: SafetyChain, config: SafetyConfig) -> None:
    result = chain.evaluate(revert(config, adapter="git_pr"), ctx(config, controllers=[argocd()]))
    assert verdict(result, "self_heal_owner").outcome == "pass"


def test_et45_active_deny_window_means_no_false_refusal(chain: SafetyChain, config: SafetyConfig) -> None:
    window_end = NOW + timedelta(minutes=40)
    result = chain.evaluate(revert(config), ctx(config, controllers=[argocd(deny_window_ends=window_end)]))
    assert verdict(result, "self_heal_owner").outcome == "pass"


def test_et46_flux_interval_revert_is_refused(chain: SafetyChain, config: SafetyConfig) -> None:
    flux = Controller(name="ledger-kustomization", kind="flux", owns_target=True, interval_seconds=600)
    v = verdict(chain.evaluate(revert(config), ctx(config, controllers=[flux])), "self_heal_owner")
    assert v.outcome == "refuse" and "10 min" in v.reason


def test_controller_not_owning_target_is_ignored(chain: SafetyChain, config: SafetyConfig) -> None:
    result = chain.evaluate(revert(config), ctx(config, controllers=[argocd(owns_target=False)]))
    assert verdict(result, "self_heal_owner").outcome == "pass"


def test_sync_window_defers_a_git_action(chain: SafetyChain, config: SafetyConfig) -> None:
    window_end = NOW + timedelta(minutes=40)
    result = chain.evaluate(
        revert(config, adapter="git_pr"), ctx(config, controllers=[argocd(deny_window_ends=window_end)])
    )
    v = verdict(result, "sync_window")
    assert v.outcome == "hold" and "deferred" in v.reason


# ---------- 5 idempotency, 6 blast_radius (ET-47) ----------


def test_et47_non_idempotent_action_is_held_with_reason(chain: SafetyChain, config: SafetyConfig) -> None:
    inp = PlanInput(Mechanism.POD_CRASH_LOOP, "payments-api", "Pod/ledger-7f", "ledger-service", [])
    quarantine = build_actions(inp, config)[0]
    v = verdict(chain.evaluate(quarantine, ctx(config)), "idempotency")
    assert v.outcome == "hold" and "non_idempotent" in v.reason


def test_et47_unlisted_action_is_refused(chain: SafetyChain, config: SafetyConfig) -> None:
    wild = PlannedAction.draft(
        order=1,
        spec=config.action("kubectl_delete_namespace"),
        target="Namespace/payments",
        params={},
        reversibility="none",
    )
    result = chain.evaluate(wild, ctx(config))
    assert result.decision == "refuse"
    assert any(v.outcome == "refuse" and "allowlist" in v.reason for v in result.verdicts)


def test_blast_radius_above_config_is_held(chain: SafetyChain, config: SafetyConfig) -> None:
    wide = replace(revert(config), blast_radius={"services": ["ledger-service", "payments-api"]})
    assert verdict(chain.evaluate(wide, ctx(config)), "blast_radius").outcome == "hold"


# ---------- 7 value_sanity (ET-49) ----------


def test_et49_rollback_to_zero_is_refused(chain: SafetyChain, config: SafetyConfig) -> None:
    result = chain.evaluate(revert(config, previous="0"), ctx(config))
    v = verdict(result, "value_sanity")
    assert v.outcome == "refuse"
    assert "maxConnections" in v.reason and "0" in v.reason
    assert result.decision == "refuse"


def test_value_sanity_rejects_non_numbers_for_numeric_rules(chain: SafetyChain, config: SafetyConfig) -> None:
    assert (
        verdict(chain.evaluate(revert(config, previous="lots"), ctx(config)), "value_sanity").outcome
        == "refuse"
    )


# ---------- 8 autonomy ----------


def test_autonomy_l0_refuses_l2_holds_l3_eligible_passes(chain: SafetyChain, config: SafetyConfig) -> None:
    inp = PlanInput(Mechanism.METASTABLE_STORM, "payments-api", "Route/charge", "payments-api", [])
    assert verdict(chain.evaluate(revert(config), ctx(config, autonomy=L.L0)), "autonomy").outcome == "refuse"
    assert verdict(chain.evaluate(revert(config), ctx(config, autonomy=L.L2)), "autonomy").outcome == "hold"
    # set_field's catalogue level is L2, so even at L3 it needs a human
    assert verdict(chain.evaluate(revert(config), ctx(config, autonomy=L.L3)), "autonomy").outcome == "hold"
    escalate = build_actions(inp, config)[-1]
    assert verdict(chain.evaluate(escalate, ctx(config, autonomy=L.L3)), "autonomy").outcome == "pass"


def test_effective_autonomy_is_the_minimum_and_kill_switch_is_l0() -> None:
    assert effective_autonomy(per_action=L.L3, incident_override=L.L1, global_default=L.L2) is L.L1
    assert effective_autonomy(per_action=L.L2, incident_override=None, global_default=L.L3) is L.L2
    assert (
        effective_autonomy(per_action=L.L3, incident_override=None, global_default=L.L3, kill_switch=True)
        is L.L0
    )


# ---------- 9 approval + aggregation ----------


def test_hold_without_approval_waits_for_a_named_human(chain: SafetyChain, config: SafetyConfig) -> None:
    result = chain.evaluate(revert(config), ctx(config, last_change=change(10)))
    assert verdict(result, "approval").outcome == "hold"
    assert result.decision == "hold"


def test_approval_for_exact_args_hash_converts_holds(chain: SafetyChain, config: SafetyConfig) -> None:
    action = revert(config)
    ok = Approval(actor="demo-sre", role="sre_oncall", args_hash=action.args_hash)
    result = chain.evaluate(action, ctx(config, last_change=change(10), approvals=[ok]))
    assert verdict(result, "human_recency").outcome == "hold"  # the hold stays visible
    assert verdict(result, "approval").outcome == "pass"
    assert "demo-sre" in verdict(result, "approval").reason
    assert result.decision == "allow"


def test_approval_for_other_args_hash_does_not_count(chain: SafetyChain, config: SafetyConfig) -> None:
    other = Approval(actor="demo-sre", role="sre_oncall", args_hash="sha256:other")
    result = chain.evaluate(revert(config), ctx(config, last_change=change(10), approvals=[other]))
    assert result.decision == "hold"


def test_agent_or_rejected_approval_does_not_count(chain: SafetyChain, config: SafetyConfig) -> None:
    action = revert(config)
    by_agent = Approval(actor="agent", role="agent", args_hash=action.args_hash)
    rejected = Approval(actor="demo-sre", role="sre_oncall", args_hash=action.args_hash, decision="rejected")
    result = chain.evaluate(action, ctx(config, last_change=change(10), approvals=[by_agent, rejected]))
    assert result.decision == "hold"


def test_approval_never_overrides_a_refusal(chain: SafetyChain, config: SafetyConfig) -> None:
    action = revert(config, previous="0")
    ok = Approval(actor="demo-sre", role="sre_oncall", args_hash=action.args_hash)
    assert chain.evaluate(action, ctx(config, approvals=[ok])).decision == "refuse"


def test_all_pass_means_allow(chain: SafetyChain, config: SafetyConfig) -> None:
    inp = PlanInput(Mechanism.METASTABLE_STORM, "payments-api", "Route/charge", "payments-api", [])
    escalate = build_actions(inp, config)[-1]
    result = chain.evaluate(escalate, ctx(config))
    assert result.decision == "allow"
    assert {v.outcome for v in result.verdicts} == {"pass"}


# ---------- scenario facts (plan 4.11 examples) ----------


def test_scenario_a_corrected_ten_minute_old_human_change_holds(
    chain: SafetyChain, config: SafetyConfig
) -> None:
    c = change(
        10, "farhana.akter@kolapata.example", message="hotfix: cap ledger upstream connections during freeze"
    )
    result = chain.evaluate(revert(config), ctx(config, last_change=c, autonomy=L.L2))
    assert result.decision == "hold"
    assert "10 min" in verdict(result, "human_recency").reason
