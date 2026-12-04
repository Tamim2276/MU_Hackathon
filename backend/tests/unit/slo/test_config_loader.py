"""Y1 S1 — validated YAML config (R1 "configuration, not constants"; ET-05, ET-09)."""

from __future__ import annotations

import copy
from datetime import timedelta
from pathlib import Path

import pytest
import yaml

from chabagan.adapters.config.yaml_loader import (
    ConfigError,
    load_raw_configs,
    load_slo_config,
    parse_slo_config,
)

REPO = Path(__file__).resolve().parents[4]
CONFIG_DIR = REPO / "config"


@pytest.fixture()
def slo_data() -> dict:
    """The team's real config/slo.yaml as a dict, so each test mutates one thing."""
    return yaml.safe_load((CONFIG_DIR / "slo.yaml").read_text(encoding="utf-8"))


def test_repo_slo_yaml_maps_to_domain() -> None:
    cfg = load_slo_config(CONFIG_DIR)
    svc = cfg.for_service("payments-api")
    assert svc.objective == pytest.approx(0.999)
    assert svc.window_days == 30
    assert svc.budgeting == "occurrences"
    assert [r.id for r in svc.exclusions] == ["canary-route", "mesh-local-rate-limit", "retried-attempt"]
    assert all(r.enabled for r in svc.exclusions)
    assert len(svc.ladder) == 4
    t1 = svc.ladder[0]
    assert (t1.tier, t1.long, t1.short, t1.factor, t1.action) == (
        1,
        timedelta(hours=1),
        timedelta(minutes=5),
        14.4,
        "page",
    )
    assert svc.long_window_assumption == "sustained"
    assert svc.latency is not None and svc.latency.route == "/v1/payments/charge"
    assert (svc.min_events_short, svc.min_events_long) == (100, 1000)
    assert cfg.reading == "corrected"
    assert cfg.requests_per_second == 100
    assert cfg.max_queries_per_cycle == 50


@pytest.mark.parametrize("bad", [1.0, 0, 1.5, -0.1, "x"])
def test_invalid_objective_rejected(slo_data: dict, bad: object) -> None:  # ET-05
    slo_data["services"]["payments-api"]["objective"] = bad
    with pytest.raises(ConfigError) as err:
        parse_slo_config(slo_data)
    assert "services.payments-api.objective" in str(err.value)


def test_three_tier_ladder_loads(slo_data: dict) -> None:  # ET-09
    slo_data["burn_rate_ladder"] = slo_data["burn_rate_ladder"][:3]
    cfg = parse_slo_config(slo_data)
    assert [t.tier for t in cfg.for_service("payments-api").ladder] == [1, 2, 3]


def test_objective_comes_from_config_not_code(slo_data: dict) -> None:
    slo_data["services"]["payments-api"]["objective"] = 0.99
    svc = parse_slo_config(slo_data).for_service("payments-api")
    assert svc.allowed_error_rate == pytest.approx(0.01)


def test_tier_long_window_must_exceed_short(slo_data: dict) -> None:
    slo_data["burn_rate_ladder"][0]["long"] = "5m"
    with pytest.raises(ConfigError, match="burn_rate_ladder"):
        parse_slo_config(slo_data)


def test_bad_duration_rejected(slo_data: dict) -> None:
    slo_data["burn_rate_ladder"][0]["short"] = "5 minutes"
    with pytest.raises(ConfigError, match="burn_rate_ladder"):
        parse_slo_config(slo_data)


def test_duplicate_tier_rejected(slo_data: dict) -> None:
    slo_data["burn_rate_ladder"].append(copy.deepcopy(slo_data["burn_rate_ladder"][0]))
    with pytest.raises(ConfigError, match="tier"):
        parse_slo_config(slo_data)


def test_empty_ladder_rejected(slo_data: dict) -> None:
    slo_data["burn_rate_ladder"] = []
    with pytest.raises(ConfigError, match="burn_rate_ladder"):
        parse_slo_config(slo_data)


def test_duplicate_exclusion_id_rejected(slo_data: dict) -> None:
    slo_data["exclusions"].append(copy.deepcopy(slo_data["exclusions"][0]))
    with pytest.raises(ConfigError, match="canary-route"):
        parse_slo_config(slo_data)


def test_unknown_match_key_rejected(slo_data: dict) -> None:
    slo_data["exclusions"][0]["match"] = {"is_canry": True}
    with pytest.raises(ConfigError, match="is_canry"):
        parse_slo_config(slo_data)


def test_unknown_long_window_assumption_rejected(slo_data: dict) -> None:
    slo_data["long_window_assumption"] = "optimistic"
    with pytest.raises(ConfigError, match="long_window_assumption"):
        parse_slo_config(slo_data)


def test_unknown_top_level_key_rejected(slo_data: dict) -> None:
    slo_data["exclusionz"] = []
    with pytest.raises(ConfigError, match="exclusionz"):
        parse_slo_config(slo_data)


def test_disabled_rule_is_kept_with_enabled_false(slo_data: dict) -> None:
    slo_data["exclusions"][0]["enabled"] = False
    rules = parse_slo_config(slo_data).for_service("payments-api").exclusions
    assert rules[0].id == "canary-route" and rules[0].enabled is False


def test_unknown_service_is_never_substituted() -> None:
    cfg = load_slo_config(CONFIG_DIR)
    with pytest.raises(KeyError, match="payments-apii"):
        cfg.for_service("payments-apii")


def test_exclusion_rule_explains_itself() -> None:
    rules = load_slo_config(CONFIG_DIR).for_service("payments-api").exclusions
    assert rules[0].describe() == "canary-route: is_canary = true"
    assert rules[2].describe() == "retried-attempt: attempt_number > 1"


def test_missing_file_names_the_path(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="slo.yaml"):
        load_slo_config(tmp_path)


def test_non_mapping_yaml_rejected(tmp_path: Path) -> None:
    (tmp_path / "slo.yaml").write_text("- just\n- a list\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="mapping"):
        load_slo_config(tmp_path)


def test_all_four_team_config_files_parse() -> None:
    raw = load_raw_configs(CONFIG_DIR)
    assert set(raw) == {"slo", "safety", "agent", "platform"}
    assert all(isinstance(body, dict) for body in raw.values())
