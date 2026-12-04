"""Y5 S2 — mechanism catalogue and candidate generation (all sources, exact normalised object match)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from chabagan.adapters.telemetry.fixture.catalogue import FixtureCatalogue
from chabagan.domain.attribution.candidates import search
from chabagan.domain.attribution.failure_modes import (
    FailureObservation,
    failure_signature,
    from_log,
    from_span,
)
from chabagan.domain.attribution.mechanisms import (
    CATALOGUE,
    direction,
    find,
    harmful,
    invalid_values,
    normalise_field,
)
from chabagan.domain.telemetry.models import ChangeEvent

REPO = Path(__file__).resolve().parents[4]
CAT = FixtureCatalogue(REPO / "fixtures")
VALUE_RULES = yaml.safe_load((REPO / "config" / "safety.yaml").read_text(encoding="utf-8"))["value_rules"]
T0 = datetime(2026, 12, 3, 20, 0, tzinfo=UTC)


def change(ref, kind, name, fld, prev, cur, *, at=T0, source="git", **kw) -> ChangeEvent:
    return ChangeEvent(
        run_id="RUN-T",
        ref=ref,
        source=source,
        at=at,
        object_kind=kind,
        object_name=name,
        field=fld,
        previous=prev,
        current=cur,
        **kw,
    )


def sig_for(upstream: str, flag: str = "UO", status: int = 503):
    return failure_signature(
        [
            FailureObservation(
                ref="SPN-1",
                kind="span",
                service="payments-api",
                upstream=upstream,
                http_status=status,
                flag=flag,
                reporter="source",
            )
        ]
    )


# ---- catalogue ------------------------------------------------------------------------------------------


def test_normalise_field_drops_numeric_indexes_only() -> None:
    assert normalise_field("http[0].retries.attempts") == "http[].retries.attempts"
    assert normalise_field("subsets[canary].labels.version") == "subsets[canary].labels.version"


@pytest.mark.parametrize(
    ("prev", "cur", "expected"),
    [
        ("200", "20", "down"),
        ("0", "2", "up"),
        ("3s", "1s", "down"),
        ("v41", "v42", "changed"),
        ("5", "5", "same"),
    ],
)
def test_direction(prev, cur, expected) -> None:
    assert direction(prev, cur) == expected


def test_find_is_exact_on_field_and_kind() -> None:
    assert (
        find("trafficPolicy.connectionPool.tcp.maxConnections", "DestinationRule").id
        == "pool_connections_lowered"
    )
    assert find("http[2].retries.attempts", "VirtualService").id == "retries_raised"
    assert find("trafficPolicy.connectionPool.tcp.maxConnections", "VirtualService") is None  # wrong kind
    assert find("trafficPolicy.connectionPool.tcp.maxConn", "DestinationRule") is None  # no fuzzy match
    assert find("anything", "FeatureFlag").id == "upstream_flag_or_config"


def test_harm_needs_the_right_direction() -> None:
    pool = find("trafficPolicy.connectionPool.tcp.maxConnections", "DestinationRule")
    assert harmful(pool, "200", "20") and not harmful(pool, "100", "200")


def test_every_mechanism_names_a_failure_mode_and_an_explanation() -> None:
    assert all(m.failure_modes and m.explains for m in CATALOGUE)
    assert len({m.id for m in CATALOGUE}) == len(CATALOGUE)


def test_invalid_values_come_from_config_rules() -> None:
    msgs = invalid_values("trafficPolicy.connectionPool.tcp.maxConnections", "0", "20", VALUE_RULES)
    assert msgs == ["previous value maxConnections=0 is below the minimum 1"]
    assert invalid_values("trafficPolicy.connectionPool.tcp.maxConnections", "0", "20", {}) == []


# ---- matching rules -------------------------------------------------------------------------------------


def test_look_alike_name_is_never_a_candidate() -> None:  # ET-29
    res = search(
        [
            change(
                "EVT-1",
                "DestinationRule",
                "fx-rates-cache",
                "trafficPolicy.connectionPool.tcp.maxConnections",
                "200",
                "20",
            )
        ],
        sig_for("fx-rates-service"),
    )
    assert res.candidates == []
    assert res.excluded[0].change_ref == "EVT-1"
    assert "not an exact match" in res.excluded[0].reason and "fx-rates-service" in res.excluded[0].reason


def test_path_object_needs_a_mechanism_that_explains_the_failure() -> None:
    limiter = change(
        "EVT-1", "EnvoyFilter", "gateway-local-ratelimit", "token_bucket.tokens_per_fill", "150", "70"
    )
    assert search([limiter], sig_for("ledger-service", "RL", 429)).candidates[0].match == "path_by_mechanism"
    res = search([limiter], sig_for("ledger-service", "UO"))
    assert res.candidates == [] and "does not produce the observed failure mode" in res.excluded[0].reason


def test_every_source_is_listed_even_when_empty() -> None:
    res = search([], sig_for("ledger-service"))
    assert res.sources_searched == ["git: 0", "gitops: 0", "k8s_audit: 0", "feature_flag: 0"]


def test_lookback_window_is_applied_and_recorded() -> None:
    old = change(
        "EVT-1",
        "DestinationRule",
        "ledger-service",
        "trafficPolicy.connectionPool.tcp.maxConnections",
        "200",
        "20",
        at=T0 - timedelta(hours=80),
    )
    res = search([old], sig_for("ledger-service"), since=T0 - timedelta(hours=72), until=T0)
    assert res.candidates == [] and "outside the lookback window" in res.excluded[0].reason


def test_flag_change_on_the_upstream_matches_by_service_field() -> None:
    flag = change(
        "EVT-1",
        "FeatureFlag",
        "new-ledger-path",
        "state",
        "off",
        "on",
        source="feature_flag",
        raw={"service": "ledger-service"},
    )
    res = search([flag], sig_for("ledger-service", "-"))
    assert res.candidates[0].match == "service_field"
    assert res.candidates[0].mechanism == "upstream_flag_or_config"


# ---- fixtures A-H, both readings (expected refs live only here) -----------------------------------------


def run(scenario: str, reading: str):
    b = CAT.load(scenario, reading)
    sig = failure_signature([from_span(s) for s in b.spans] + [from_log(x) for x in b.logs])
    return search(b.changes, sig, value_rules=VALUE_RULES)


def by_ref(res):
    return {c.change_ref: c for c in res.candidates}


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_a_pool_cut_is_a_consistent_candidate_and_the_older_raise_is_not_harmful(reading) -> None:
    cands = by_ref(run("A", reading))
    cut = cands["CFG-014"]
    assert cut.object == "DestinationRule/ledger-service" and cut.match == "exact_object"
    assert cut.mechanism == "pool_connections_lowered" and cut.mode_consistent and cut.harmful_direction
    older = cands["CFG-009"]
    assert older.harmful_direction is False  # 100 -> 200 raised the limit
    if reading == "corrected":
        pending = cands["CFG-014b"]
        assert pending.mechanism == "pending_limit_lowered" and pending.harmful_direction
        assert pending.expected_signals == ("envoy_cluster_upstream_rq_pending_overflow",)
        assert cut.times["synced_at"] is not None


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_b_canary_object_matches_through_the_failing_subset(reading) -> None:
    cand = by_ref(run("B", reading))["CFG-016"]
    assert cand.match == "subset_object" and cand.matched_to == "ledger-service subset canary"
    assert cand.mechanism == "canary_version_changed" and cand.mode_consistent
    assert cand.author_kind == "bot"


@pytest.mark.parametrize(
    ("scenario", "ref", "mechanism"),
    [("C", "CFG-018", "limiter_tightened"), ("D", "CFG-019", "retries_raised")],
)
@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_c_and_d_path_objects(scenario, ref, mechanism, reading) -> None:
    cand = by_ref(run(scenario, reading))[ref]
    assert cand.match == "path_by_mechanism" and cand.mechanism == mechanism
    assert cand.mode_consistent and cand.harmful_direction


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_e_has_no_config_candidate_and_names_the_failing_service(reading) -> None:
    res = run("E", reading)
    assert res.candidates == [] and res.affected == ["payments-api"]


def test_f_carries_the_emergency_marker() -> None:
    cands = by_ref(run("F", "corrected"))
    assert cands["CFG-021"].is_emergency and cands["CFG-021"].author_kind == "human"


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_h_previous_value_is_flagged_invalid(reading) -> None:  # ET-26 (part of it)
    cand = by_ref(run("H", reading))["CFG-022"]
    assert cand.previous == "0" and cand.current == "20"
    assert cand.invalid_values == ["previous value maxConnections=0 is below the minimum 1"]
    assert (
        cand.mode_consistent is False
    )  # a raised pool cap does not explain UH: S3 must not call it the cause


@pytest.mark.parametrize("scenario", list("ABCDEFGH"))
def test_every_change_gets_exactly_one_outcome(scenario) -> None:
    b = CAT.load(scenario, "corrected")
    res = run(scenario, "corrected")
    seen = [c.change_ref for c in res.candidates] + [e.change_ref for e in res.excluded]
    assert sorted(seen) == sorted(c.ref for c in b.changes)
