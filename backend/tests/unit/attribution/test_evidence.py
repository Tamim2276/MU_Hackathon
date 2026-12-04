"""Y5 S4 — evidence linker: >= 1 metric, log and span per claim, each with its query; gaps listed."""

from __future__ import annotations

import pytest

from chabagan.domain.attribution.candidates import search
from chabagan.domain.attribution.evidence import ROLES, link_evidence
from chabagan.domain.attribution.failure_modes import failure_signature, from_log, from_span
from chabagan.domain.attribution.ranking import decide, observed_from
from tests.unit.attribution.test_ranking import CAT, VALUE_RULES


def evidence(scenario: str, reading: str, *, drop=()):
    b = CAT.load(scenario, reading)
    spans = [] if "span" in drop else b.spans
    logs = [] if "log" in drop else b.logs
    changes = [] if "change" in drop else b.changes
    sig = failure_signature([from_span(s) for s in spans] + [from_log(x) for x in logs])
    failed = [r for r in b.requests if r.failed]
    canary = sum(1 for r in failed if r.is_canary)
    obs = observed_from(
        [(m.name, m.value) for m in b.metrics],
        {"canary": canary} if canary else {},
        available={"metric": len(b.metrics), "log": len(logs), "span": len(spans), "change": len(changes)},
        onset=min((r.ts for r in failed), default=b.window_start),
    )
    d = decide(search(changes, sig, value_rules=VALUE_RULES), sig, obs)
    ev = link_evidence(
        d, sig, metrics=b.metrics, logs=logs, spans=spans, changes=changes, edge_service="payments-api"
    )
    return d, ev


def refs(ev, kind, role="supports"):
    return [i.ref for i in ev.of(kind, role)]


def labels(ev, kind, role="supports"):
    return " | ".join(i.label for i in ev.of(kind, role))


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_a_claim_has_metric_log_and_span_each_with_a_query(reading) -> None:  # ET-20
    _, ev = evidence("A", reading)
    assert ev.minimum_met and ev.missing == []
    for item in ev.items:
        assert item.query and item.role in ROLES
    assert "envoy_cluster_upstream_cx_overflow" in labels(ev, "metric")
    assert "UO" in labels(ev, "span")
    assert "overflow" in labels(ev, "log")
    assert refs(ev, "change") == (["CFG-014", "CFG-014b"] if reading == "corrected" else ["CFG-014"])
    assert refs(ev, "change", "rules_out") == ["CFG-009"]


def test_corrected_a_pending_overflow_counts_the_503s_and_cx_overflow_is_the_early_signal() -> None:  # ET-21
    _, ev = evidence("A", "corrected")
    text = labels(ev, "metric")
    assert "envoy_cluster_upstream_rq_pending_overflow" in text and "equals the" in text
    assert "the early signal" in text


def test_healthy_upstream_server_span_rules_out_a_genuine_upstream_error() -> None:
    _, ev = evidence("A", "corrected")
    ruled = ev.of("span", "rules_out")
    assert ruled and all(i.about == "genuine upstream error" for i in ruled)


def test_b_cites_canary_errors_at_the_edge_and_both_sides_of_the_call() -> None:  # ET-22
    _, ev = evidence("B", "corrected")
    assert "rollout=canary" in labels(ev, "metric")
    assert {"CLIENT", "SERVER"} <= {w for i in ev.of("span") for w in ("CLIENT", "SERVER") if w in i.label}
    assert ev.minimum_met


def test_c_limiter_shed_counter_is_cited() -> None:
    _, ev = evidence("C", "corrected")
    assert "envoy_http_local_rate_limited" in labels(ev, "metric")
    assert "status=429" in labels(ev, "metric")


def test_e_pod_evidence_names_the_pod_readiness_and_restarts() -> None:  # ET-25
    d, ev = evidence("E", "corrected")
    assert d.cause_kind == "pod"
    text = labels(ev, "metric")
    assert "kube_pod_status_ready" in text and "kube_pod_container_status_restarts_total" in text
    assert "Back-off restarting failed container" in labels(ev, "log")
    assert refs(ev, "change") == []


def test_h_cites_the_down_upstream_and_its_fatal_log() -> None:
    _, ev = evidence("H", "corrected")
    assert "no ready replica" in labels(ev, "metric")
    assert "maxConnections=0" in labels(ev, "log")


def test_missing_signal_is_a_gap_item_not_an_invented_value() -> None:
    _, ev = evidence("G", "part1")
    gaps = ev.of("metric", "gap")
    assert gaps and all(i.ref is None and "no samples" in i.label for i in gaps)


def test_a_kind_with_nothing_behind_it_is_listed_as_missing() -> None:
    _, ev = evidence("G", "part1")  # its logs are about the controller, not about the failing calls
    assert not ev.of("log")
    assert ev.missing == ["no supporting log line for DestinationRule/ledger-service"]
    assert not ev.minimum_met


def test_unattributed_has_no_invented_evidence() -> None:  # ET-27
    d, ev = evidence("A", "corrected", drop=("span", "log", "change"))
    assert d.status == "UNATTRIBUTED"
    assert ev.of("span") == [] and ev.of("log") == [] and ev.of("change") == []
    assert ev.missing == ["no log lines", "no trace spans", "no change events"]


@pytest.mark.parametrize("scenario", list("ABCDEF"))
def test_every_attributed_scenario_meets_the_minimum(scenario) -> None:
    d, ev = evidence(scenario, "corrected")
    assert d.status == "ATTRIBUTED"
    assert ev.minimum_met, ev.missing
