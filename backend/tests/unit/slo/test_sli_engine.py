"""Y3 — SLO engine: exclusions, two paths, multi-window burn, assumptions, budget (ET-01…ET-10, ET-15)."""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from chabagan.adapters.clock.clocks import FixedClock
from chabagan.adapters.config.yaml_loader import load_slo_config
from chabagan.adapters.persistence.memory.telemetry import InMemoryTelemetryStore
from chabagan.adapters.telemetry.fixture.catalogue import FixtureCatalogue
from chabagan.application.usecases.analysis.observe import RequestPathEvaluator, StaticConfig
from chabagan.application.usecases.analysis.replay import ReplayScenario, StartRun
from chabagan.domain.slo.config import ExclusionRule
from chabagan.domain.slo.sli import request_sli
from chabagan.domain.telemetry.models import RequestObservation

REPO = Path(__file__).resolve().parents[4]
CONFIG = load_slo_config(REPO / "config")
CASES = json.loads((REPO / "tests/acceptance/cases-part1.json").read_text(encoding="utf-8"))["cases"]
T0 = datetime(2026, 12, 2, 20, 0, tzinfo=UTC)
END = T0 + timedelta(minutes=5)


def _with(svc_changes: dict | None = None, **top) -> StaticConfig:
    svc = CONFIG.for_service("payments-api")
    if svc_changes:
        svc = dataclasses.replace(svc, **svc_changes)
    cfg = dataclasses.replace(CONFIG, services={"payments-api": svc}, **top)
    return StaticConfig(cfg)


class Harness:
    def __init__(self, fixtures: Path = REPO / "fixtures", config: StaticConfig | None = None) -> None:
        self.store = InMemoryTelemetryStore()
        self.replay = ReplayScenario(FixtureCatalogue(fixtures), self.store, self.store, FixedClock(T0))
        self.config = config or StaticConfig(CONFIG)
        self.evaluator = RequestPathEvaluator(self.store, self.store, self.replay.clock, self.config)

        self.runs: dict[tuple[str, str], str] = {}

    def snapshot(self, scenario: str, reading: str, at: datetime = END, config: StaticConfig | None = None):
        key = (scenario, reading)
        if key not in self.runs:  # one ingest per scenario; every evaluation reads the same stored rows
            self.runs[key] = self.replay.start(StartRun(scenario, reading)).id
        run = self.store.get(self.runs[key])
        ev = (
            self.evaluator
            if config is None
            else RequestPathEvaluator(self.store, self.store, self.replay.clock, config)
        )
        return ev.evaluate(run.id, "payments-api", at=at)


@pytest.fixture(scope="module")
def harness() -> Harness:
    return Harness()


def _expected(case: dict, reading: str) -> dict:
    exp = {
        "requests": case["requests"],
        "raw_errors": case["raw_errors"],
        "excluded": dict(case.get("excluded", {})),
        "errors": case.get("user_visible", {}).get("errors"),
        "total": case.get("user_visible", {}).get("total"),
        "burn": case.get("user_visible", {}).get("burn_rate"),
    }
    corr = case.get("corrected", {}) if reading == "corrected" else {}
    exp["excluded"].update(corr.get("excluded", {}))
    for k_from, k_to in (("errors", "errors"), ("total", "total"), ("burn_rate", "burn")):
        if k_from in corr.get("user_visible", {}):
            exp[k_to] = corr["user_visible"][k_from]
    if reading == "corrected" and case["id"] == "B":
        exp["raw_errors"] = (
            4260  # Section 17: corrected B total 4,260 / 30,000 (cases file keeps the Part I 4,261)
        )
    return exp


@pytest.mark.parametrize("reading", ["part1", "corrected"])
@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_part1_numbers_match_acceptance_cases(harness: Harness, case: dict, reading: str) -> None:  # ET-01
    snap = harness.snapshot(case["id"], reading)
    exp = _expected(case, reading)
    assert snap.totals["seen"] == exp["requests"]
    assert snap.totals["raw_errors"] == exp["raw_errors"]
    removed = {e.rule_id: e.removed for e in snap.exclusions}
    for rule_id, n in exp["excluded"].items():
        assert removed[rule_id] == n, rule_id
    if exp["errors"] is not None:
        assert snap.totals["user_visible_errors"] == exp["errors"]
        assert snap.totals["user_visible"] == exp["total"]
        # the cases file rounds burn (181 / 25,920 = 6.98x is written as 7)
        assert snap.single_window_burn["burn"] == pytest.approx(exp["burn"], rel=1e-2)


@pytest.mark.parametrize(
    ("scenario", "sli", "burn"),
    [("A", 0.858, 142), ("F", 0.858, 142), ("G", 0.858, 142), ("H", 0.3432, 656.8), ("E", 0.9996, 0.4)],
)
def test_appendix_numbers(harness: Harness, scenario: str, sli: float, burn: float) -> None:
    snap = harness.snapshot(scenario, "corrected")
    assert snap.sli == pytest.approx(sli, abs=1e-4)
    assert snap.single_window_burn["burn"] == pytest.approx(burn, rel=1e-3)


def test_sli_without_canary_rule(harness: Harness) -> None:  # ET-02
    snap = harness.snapshot("B", "corrected")
    canary = next(e for e in snap.exclusions if e.rule_id == "canary-route")
    assert canary.sli_without == pytest.approx(0.858, abs=1e-6)
    assert canary.error_rate_without == pytest.approx(0.142, abs=1e-6)
    disabled = _with(
        {
            "exclusions": [
                dataclasses.replace(r, enabled=r.id != "canary-route")
                for r in CONFIG.for_service("payments-api").exclusions
            ]
        }
    )
    recomputed = harness.snapshot("B", "corrected", config=disabled)
    assert recomputed.sli == pytest.approx(canary.sli_without, abs=1e-9)


def test_row_matching_two_rules_counts_in_both_but_leaves_kept_once() -> None:  # ET-03
    rules = CONFIG.for_service("payments-api").exclusions
    both = RequestObservation("R", 1, T0, "/", "payments-api", "error", 2, True, False, 10)
    plain = RequestObservation("R", 2, T0, "/", "payments-api", "success", 1, False, False, 10)
    res = request_sli([both, plain], rules)
    removed = {e.rule_id: e.removed for e in res.exclusions}
    assert removed == {"canary-route": 1, "mesh-local-rate-limit": 0, "retried-attempt": 1}
    assert res.seen == 2 and res.kept == 1 and res.errors == 0


def test_objective_change_recomputes_on_same_rows(harness: Harness) -> None:  # ET-04 (domain part)
    snap = harness.snapshot("A", "corrected", config=_with({"objective": 0.99}))
    assert snap.single_window_burn["burn"] == pytest.approx(14.2, rel=1e-3)
    assert snap.totals["seen"] == 30000 and snap.objective == 0.99
    assert snap.tiers[0].fired is False and snap.tiers[0].long_burn == pytest.approx(14.2, rel=1e-3)


def test_long_window_assumptions_both_shown(harness: Harness) -> None:  # ET-06
    sustained = harness.snapshot("A", "corrected")
    t1 = sustained.tiers[0]
    assert t1.long_burn == pytest.approx(142, rel=1e-3) and t1.fired
    assert t1.long_clean_prior == pytest.approx(11.83, abs=0.01)
    assert sustained.assumption["alternative"]["long_burns"]["1h"] == pytest.approx(11.83, abs=0.01)
    assert sustained.decision["page"] and sustained.decision["severity_hint"] == "SEV-1"
    assert (
        sustained.decision["reason"] == "tier 1 fired: 1h 142x and 5m 142x >= 14.4x (assumption: sustained)"
    )
    clean = harness.snapshot("A", "corrected", config=_with({"long_window_assumption": "clean_prior"}))
    assert clean.tiers[0].long_burn == pytest.approx(11.83, abs=0.01) and not clean.tiers[0].fired
    assert not clean.decision["page"]
    strict = harness.snapshot("A", "corrected", config=_with({"long_window_assumption": "require_data"}))
    assert all(not t.fired and "insufficient data" in t.note for t in strict.tiers)


def test_empty_window_is_no_data_never_100(harness: Harness) -> None:  # ET-07
    snap = harness.snapshot("A", "part1", at=T0 - timedelta(seconds=1))
    assert snap.no_data and snap.sli is None and snap.error_rate is None
    assert snap.budget is None and "no data" in snap.decision["reason"]


def test_disabled_rule_shows_enabled_false_and_zero(harness: Harness) -> None:  # ET-08
    rules = [
        dataclasses.replace(r, enabled=r.id != "mesh-local-rate-limit")
        for r in CONFIG.for_service("payments-api").exclusions
    ]
    snap = harness.snapshot("C", "corrected", config=_with({"exclusions": rules}))
    shed = next(e for e in snap.exclusions if e.rule_id == "mesh-local-rate-limit")
    assert shed.enabled is False and shed.removed == 0
    assert snap.totals["user_visible_errors"] == 9105


def test_three_tier_ladder_in_engine(harness: Harness) -> None:  # ET-09
    snap = harness.snapshot(
        "A", "corrected", config=_with({"ladder": CONFIG.for_service("payments-api").ladder[:3]})
    )
    assert [t.tier for t in snap.tiers] == [1, 2, 3]


@pytest.mark.parametrize(
    ("scenario", "reading"),
    [
        ("A", "corrected"),
        ("B", "corrected"),
        ("C", "corrected"),
        ("D", "corrected"),
        ("A", "part1"),
        ("B", "part1"),
    ],
)
def test_request_and_metrics_paths_agree(harness: Harness, scenario: str, reading: str) -> None:  # ET-10
    snap = harness.snapshot(scenario, reading)
    assert snap.other_path["agrees"] is True, snap.other_path
    assert snap.other_path["error_rate"] == pytest.approx(snap.error_rate, abs=1e-6)


def test_metrics_path_waits_for_a_complete_window(harness: Harness) -> None:
    snap = harness.snapshot("A", "corrected", at=T0 + timedelta(minutes=2))
    assert snap.other_path["agrees"] is None and "no complete metric window" in snap.other_path["note"]


def test_error_budget(harness: Harness) -> None:
    snap = harness.snapshot("A", "corrected")
    assert snap.budget.allowed_failures == pytest.approx(259_200)
    assert snap.budget.consumed == 4260
    assert snap.budget.consumed_pct == pytest.approx(1.64, abs=0.01)
    assert snap.budget.remaining_pct == pytest.approx(98.36, abs=0.01)


def test_canary_subset_is_sev2_without_page(harness: Harness) -> None:
    snap = harness.snapshot("B", "corrected")
    assert not snap.decision["page"] and snap.decision["fired_tiers"] == []
    assert snap.decision["severity_hint"] == "SEV-2"
    assert snap.decision["subsets"][0]["kind"] == "canary"


def test_part1_b_fires_tiers_2_to_4_under_sustained(harness: Harness) -> None:  # erratum 1
    snap = harness.snapshot("B", "part1")
    assert snap.decision["fired_tiers"] == [2, 3, 4]


def test_c_fires_tiers_3_and_4(harness: Harness) -> None:
    assert harness.snapshot("C", "corrected").decision["fired_tiers"] == [3, 4]


def test_mid_replay_sees_only_rows_up_to_the_clock(harness: Harness) -> None:
    snap = harness.snapshot("A", "corrected", at=T0 + timedelta(seconds=59))
    assert snap.totals["seen"] == 6000


def test_snapshot_records_config_version() -> None:
    h = Harness(config=StaticConfig(CONFIG, version=7))
    assert h.snapshot("A", "part1").config_version == 7


def test_seed_7_fixtures_give_identical_numbers(tmp_path: Path) -> None:  # ET-15
    subprocess.run(
        [
            sys.executable,
            str(REPO / "tools/make_fixtures.py"),
            "--seed",
            "7",
            "--out",
            str(tmp_path),
            "--skip-advanced",
        ],
        check=True,
        capture_output=True,
    )
    h7 = Harness(fixtures=tmp_path)
    base = Harness()
    for case in CASES:
        for reading in ("part1", "corrected"):
            if reading == "corrected" and not (tmp_path / "corrected").exists():
                continue
            a, b = base.snapshot(case["id"], reading), h7.snapshot(case["id"], reading)
            assert a.totals == b.totals, (case["id"], reading)
            assert [e.removed for e in a.exclusions] == [e.removed for e in b.exclusions]
            assert a.single_window_burn == b.single_window_burn


# ---------------------------------------------------------------- properties

rows_strategy = st.lists(
    st.builds(
        RequestObservation,
        run_id=st.just("R"),
        seq=st.integers(1, 10**6),
        ts=st.just(T0),
        route=st.just("/"),
        service=st.just("payments-api"),
        outcome=st.sampled_from(["success", "error"]),
        attempt_number=st.integers(1, 3),
        is_canary=st.booleans(),
        mesh_rejected=st.booleans(),
        latency_ms=st.just(10),
    ),
    max_size=60,
)


@settings(max_examples=150, deadline=None)
@given(rows=rows_strategy, mask=st.lists(st.booleans(), min_size=3, max_size=3))
def test_sli_is_between_0_and_1_and_disabling_never_shrinks_kept(rows, mask) -> None:
    base = CONFIG.for_service("payments-api").exclusions
    rules = [dataclasses.replace(r, enabled=m) for r, m in zip(base, mask, strict=True)]
    res = request_sli(rows, rules)
    if res.sli is not None:
        assert 0.0 <= res.sli <= 1.0
    for i, rule in enumerate(rules):
        if rule.enabled:
            fewer = [dataclasses.replace(r, enabled=r.enabled and j != i) for j, r in enumerate(rules)]
            assert request_sli(rows, fewer).kept >= res.kept
    assert sum(e.removed for e in res.exclusions) >= res.seen - res.kept


def test_rule_matching_is_config_driven() -> None:
    rule = ExclusionRule("slow-route", True, {"route": "/v1/payments/payout"})
    obs = RequestObservation("R", 1, T0, "/v1/payments/payout", "payments-api", "error", 1, False, False, 10)
    assert rule.matches(obs) and not rule.matches(dataclasses.replace(obs, route="/v1/payments/charge"))


def test_renamed_ids_give_identical_numbers(tmp_path: Path) -> None:  # ET-16
    out = tmp_path / "fx-renamed"
    subprocess.run(
        [sys.executable, str(REPO / "tools/team/rename_ids.py"), str(REPO / "fixtures"), str(out)],
        check=True,
        capture_output=True,
    )
    renamed_a = (out / "corrected/scenario-A.compact.json").read_text(encoding="utf-8")
    assert "a41f9c2" not in renamed_a and "MET-A4" not in renamed_a and "farhana.akter" not in renamed_a
    hr, base = Harness(fixtures=out), Harness()
    for case in CASES:
        for reading in ("part1", "corrected"):
            a, b = base.snapshot(case["id"], reading), hr.snapshot(case["id"], reading)
            assert a.totals == b.totals and a.decision == b.decision, (case["id"], reading)
    # principal kinds survive renaming (bots detected by rule, not by name)
    changes = FixtureCatalogue(out).load("J", "advanced").changes
    assert {c.author.kind for c in changes if c.source == "git"} == {"human", "bot"}
