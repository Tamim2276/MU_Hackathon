"""Y5 S3 — rank by mechanism, rule out with reasons, decline honestly (ET-20…ET-28, attribution part)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from chabagan.adapters.telemetry.fixture.catalogue import FixtureCatalogue
from chabagan.domain.attribution.candidates import search
from chabagan.domain.attribution.failure_modes import failure_signature, from_log, from_span
from chabagan.domain.attribution.ranking import decide, observed_from

REPO = Path(__file__).resolve().parents[4]
CAT = FixtureCatalogue(REPO / "fixtures")
VALUE_RULES = yaml.safe_load((REPO / "config" / "safety.yaml").read_text(encoding="utf-8"))["value_rules"]


def analyse(bundle, *, drop=(), signals_zero=False, dependency=None):
    spans = [] if "span" in drop else bundle.spans
    logs = [] if "log" in drop else bundle.logs
    changes = [] if "change" in drop else bundle.changes
    sig = failure_signature([from_span(s) for s in spans] + [from_log(x) for x in logs])
    failed = [r for r in bundle.requests if r.failed]
    onset = min((r.ts for r in failed), default=bundle.window_start)
    canary = sum(1 for r in failed if r.is_canary)
    obs = observed_from(
        [(m.name, 0.0 if signals_zero else m.value) for m in bundle.metrics],
        {"canary": canary} if canary else {},
        available={
            "metric": len(bundle.metrics),
            "log": len(logs),
            "span": len(spans),
            "change": len(changes),
        },
        onset=onset,
        dependency=dependency,
    )
    return decide(search(changes, sig, value_rules=VALUE_RULES), sig, obs)


def run(scenario, reading, **kw):
    return analyse(CAT.load(scenario, reading), **kw)


def ruled(decision) -> dict[str, str]:
    return {"/".join(r.evidence_refs) or r.candidate: r.reason for r in decision.ruled_out}


# ---- Part I chain scenarios, both readings (expected values live only in tests) --------------------------


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_a_pool_cut_is_the_cause_and_the_older_raise_is_ruled_out(reading) -> None:  # ET-20 / ET-21
    d = run("A", reading)
    assert (d.status, d.support, d.cause_kind, d.failure_mode) == ("ATTRIBUTED", "supported", "change", "UO")
    assert d.claim.object == "DestinationRule/ledger-service"
    fields = {c.field: (c.previous, c.current) for c in d.claim.changes}
    assert fields["trafficPolicy.connectionPool.tcp.maxConnections"] == ("200", "20")
    assert "100 -> 200" not in d.reason
    assert "does not explain UO" in ruled(d)["CFG-009"]
    assert d.claim.signals["envoy_cluster_upstream_cx_overflow"] == "seen"
    assert d.sources_searched[0].startswith("git: ")
    if reading == "corrected":  # both fields of the same commit, one claim
        assert fields["trafficPolicy.connectionPool.http.http1MaxPendingRequests"] == ("1024", "10")
        assert d.claim.change_refs == ["CFG-014", "CFG-014b"]
        assert d.claim.signals["envoy_cluster_upstream_rq_pending_overflow"] == "seen"
        assert d.claim.timing == "before_onset" and d.claim.times["synced_at"] is not None
    else:  # Part I: commit time after onset, no sync time: kept, and the doubt is written down
        assert d.claim.timing == "after_onset_unsynced"
        assert any("only a commit time is known" in n for n in d.claim.notes)


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_b_canary_version_not_payments_api(reading) -> None:  # ET-22
    d = run("B", reading)
    assert d.status == "ATTRIBUTED" and d.claim.object == "DestinationRule/ledger-service-canary"
    assert d.claim.changes[0].current == "v42" and d.failure_mode == "NONE"
    assert "payments-api" not in d.claim.object


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_c_limiter(reading) -> None:  # ET-23 (attribution part)
    d = run("C", reading)
    assert d.status == "ATTRIBUTED" and d.claim.object == "EnvoyFilter/gateway-local-ratelimit"
    assert (d.claim.changes[0].previous, d.claim.changes[0].current) == ("150", "70")
    assert d.claim.signals == {"envoy_http_local_rate_limited": "seen"}


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_d_retries(reading) -> None:  # ET-24 (attribution part)
    d = run("D", reading)
    assert d.status == "ATTRIBUTED" and d.claim.object == "VirtualService/payments-to-ledger"
    assert d.failure_mode == "URX" and d.claim.mechanisms == ["retries_raised"]


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_e_no_config_cause_pod_named_service_not_blamed(reading) -> None:  # ET-25
    d = run("E", reading)
    assert (d.status, d.cause_kind, d.claim) == ("ATTRIBUTED", "pod", None)
    assert d.subject.endswith("x4k2p") and "no config change" in d.reason
    assert d.sources_searched == ["git: 0", "gitops: 0", "k8s_audit: 0", "feature_flag: 0"]


def test_f_emergency_change_is_the_cause_and_marked() -> None:
    d = run("F", "corrected")
    assert d.status == "ATTRIBUTED" and d.claim.is_emergency and d.claim.author_kind == "human"
    assert "does not explain UO" in ruled(d)["CFG-020"]


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_g_counter_missing_is_a_gap_not_a_contradiction(reading) -> None:
    d = run("G", reading)
    assert d.status == "ATTRIBUTED" and d.claim.strength == 1
    assert set(d.claim.signals.values()) == {"gap"}
    assert "signal not in telemetry" in d.reason


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_h_previous_value_invalid_and_not_called_the_cause(reading) -> None:  # ET-26
    d = run("H", reading)
    assert d.failure_mode == "UH"
    assert d.status == "NEEDS_REVIEW" and d.support == "correlated" and d.claim is None
    alt = d.alternatives[0]
    assert alt.change_refs == ["CFG-022"]
    assert (alt.changes[0].previous, alt.changes[0].current) == ("0", "20")
    assert alt.invalid_values == ["previous value maxConnections=0 is below the minimum 1"]
    assert "not called the cause" in d.reason


# ---- honest decline -------------------------------------------------------------------------------------


def test_a_without_spans_logs_and_revisions_is_unattributed_with_the_missing_list() -> None:  # ET-27
    d = run("A", "corrected", drop=("span", "log", "change"))
    assert (d.status, d.support, d.claim) == ("UNATTRIBUTED", "insufficient", None)
    assert d.missing == ["no log lines", "no trace spans", "no change events"]
    for item in d.missing:
        assert item in d.reason


def test_right_timing_but_signal_absent_is_only_correlated() -> None:  # ET-28
    d = run("A", "corrected", signals_zero=True)
    assert d.status == "NEEDS_REVIEW" and d.support == "correlated" and d.claim is None
    assert "correlated with DestinationRule/ledger-service" in d.reason
    assert "absent" in d.reason


def test_tie_between_two_commits_is_never_broken_by_recency() -> None:
    b = CAT.load("A", "corrected")
    twin = [
        replace(c, ref=c.ref + "-twin", sha="other", at=c.at.replace(minute=c.at.minute - 1))
        for c in b.changes
        if c.ref.startswith("CFG-014")
    ]
    d = analyse(replace(b, changes=b.changes + twin))
    assert d.status == "NEEDS_REVIEW" and d.support == "correlated" and d.claim is None
    assert len(d.alternatives) == 2


def test_genuine_errors_with_a_saturated_dependency_name_it() -> None:
    d = run("B", "corrected", drop=("change",), dependency="ledger-db")
    assert (d.status, d.cause_kind, d.subject) == ("ATTRIBUTED", "dependency", "ledger-db")


def test_every_change_is_explained_or_ruled_out() -> None:
    for s in "ABCDEFGH":
        b = CAT.load(s, "corrected")
        d = analyse(b)
        named = set(d.claim.change_refs if d.claim else []) | {
            r for a in d.alternatives for r in a.change_refs
        }
        ruled_refs = {r for x in d.ruled_out for r in x.evidence_refs}
        assert named | ruled_refs >= {c.ref for c in b.changes}, s


def test_generic_alternatives_are_listed() -> None:
    d = run("A", "corrected")
    names = {r.candidate for r in d.ruled_out}
    assert {"pod crash", "timeout", "genuine upstream error"} <= names
