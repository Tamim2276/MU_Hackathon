"""Y6: blast radius, user-visible vs internal, amplification, severity by policy, alert grouping."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from chabagan.domain.impact.impact import blast_radius
from chabagan.domain.impact.severity import Alert, Subset, decide_severity, group_alerts
from chabagan.domain.telemetry.models import RequestObservation
from chabagan.entrypoints.worker.loops.attribution import assess_new, attribute_new
from tests.unit.slo.test_indicators_and_detector import _container, _replay_to_end

SUBSET_KINDS = ["canary", "pod", "route", "merchant", "internal_dependency"]
T0 = datetime(2026, 12, 3, 20, 0, tzinfo=UTC)
PAGE = {"tier": 1, "long": "1h", "short": "5m", "factor": 14.4, "action": "page", "fired": True,
        "long_burn": 45.2, "short_burn": 45.2}  # fmt: skip


def _assessed(scenario: str, reading: str = "corrected") -> tuple[dict, dict]:
    c = _container()
    c.provide("incident_command", lambda c: c.get("incident_service"))
    run_id = _replay_to_end(c, scenario, reading)
    attribute_new(c)
    assert assess_new(c) >= 1
    assert assess_new(c) == 0  # once per incident
    body = c.get("impacts").list(run_id)[0]
    return body, c.get("incident_service").get(body["incident_id"])


def _row(seq: int, service: str, outcome: str = "error", route: str = "/v1/x", attempt: int = 1):
    return RequestObservation("RUN-1", seq, T0, route, service, outcome, attempt, False, False)


# ---- ET-31: amplification, both readings ----------------------------------------------------------------


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_d_amplification_both_readings(reading: str) -> None:
    body, _ = _assessed("D", reading)
    i = body["impact"]
    amp = i["amplification"]
    # Part I reading: internal 12% against user-visible 4%: factor 3
    assert (i["user_visible_requests"], i["user_visible_errors"]) == (30000, 1200)
    assert i["user_visible_rate"] == pytest.approx(0.04) and i["internal_rate"] == pytest.approx(0.12)
    assert amp["part1_factor"] == pytest.approx(3.0)
    # corrected reading from the Envoy counters: 11.1% of attempts failed, 3 attempts per failed request,
    # 1.08x load on the upstream
    assert (amp["rq_total"], amp["rq_retry"]) == (32400, 2400)
    assert amp["failed_attempt_rate"] == pytest.approx(0.1111)
    assert amp["attempts_per_failed_request"] == pytest.approx(3.0)
    assert amp["load_amplification"] == pytest.approx(1.08)
    assert "envoy_cluster_upstream_rq_retry" in amp["method"] and i["counters"]


# ---- ET-34 / A: SEV-1 names tier, windows and factor ----------------------------------------------------


def test_a_is_sev1_and_the_reason_names_tier_windows_and_factor() -> None:
    body, inc = _assessed("A")
    sev = body["severity"]
    assert sev["level"] == "SEV-1" and sev["rule"] == 1
    assert "tier 1" in sev["reason"] and "1h" in sev["reason"] and "5m" in sev["reason"]
    assert "14.4x" in sev["reason"]
    assert inc["severity"] == "SEV-1"
    radius = body["impact"]["radius"]
    assert radius["services"] == ["payments-api"] and len(radius["routes"]) == 3


def test_et34_tier_text_from_policy() -> None:
    d = decide_severity(edge_service=True, tiers=[PAGE], subsets=[], subset_kinds=SUBSET_KINDS,
                        anomaly=None, user_visible_errors=10, attribution_support="supported")  # fmt: skip
    assert d.level == "SEV-1" and d.reason == "tier 1 fired: 1h 45.2x and 5m 45.2x >= 14.4x (page)"


# ---- B and E: subsets are SEV-2, no page --------------------------------------------------------------


def test_b_canary_subset_is_sev2_and_canary_rows_are_not_user_visible() -> None:
    body, inc = _assessed("B")
    sev, i = body["severity"], body["impact"]
    assert sev["level"] == "SEV-2" and sev["rule"] == 3 and "canary" in sev["reason"]
    assert "not paging" in sev["reason"] and inc["severity"] == "SEV-2"
    assert i["excluded"].get("canary-route", 0) > 0
    assert i["user_visible_rate"] < 0.001


def test_e_radius_is_one_pod_and_sev2() -> None:
    body, _ = _assessed("E")
    radius = body["impact"]["radius"]
    assert len(radius["pods"]) == 1 and radius["services"] == ["payments-api"]
    assert body["severity"]["level"] == "SEV-2" and radius["pods"][0] in body["severity"]["reason"]


# ---- ET-32: off the edge path never pages -----------------------------------------------------------------


def test_et32_off_edge_service_is_never_sev1() -> None:
    rows = [_row(i, "settlement-service") for i in range(50)] + [_row(99, "payments-api", "success")]
    radius = blast_radius(rows, edge_services=["gateway-edge", "payments-api"])
    assert radius.services == [] and radius.off_edge == ["settlement-service"]
    d = decide_severity(edge_service=False, tiers=[PAGE], subsets=[], subset_kinds=SUBSET_KINDS,
                        anomaly=None, user_visible_errors=50, attribution_support="supported")  # fmt: skip
    assert d.level != "SEV-1" and "off the edge" in d.reason


# ---- ET-33: the radius is not widened by namespace, team or dependency ------------------------------------


def test_et33_radius_only_lists_what_failed() -> None:
    rows = (
        [_row(i, "payments-api", route="/v1/payments/charge") for i in range(5)]
        + [_row(10, "payments-api", route="/v1/payments/status")]
        + [_row(20 + i, "ledger-service", "success") for i in range(5)]  # same namespace and team, healthy
    )
    radius = blast_radius(rows, edge_services=["gateway-edge", "payments-api", "ledger-service"])
    assert radius.services == ["payments-api"]
    assert radius.routes == ["/v1/payments/charge", "/v1/payments/status"]  # by failure count
    assert radius.off_edge == [] and radius.pods == [] and radius.merchants == []


# ---- the remaining policy lines ---------------------------------------------------------------------------


def test_ticket_tier_is_sev2_and_anomaly_is_sev3() -> None:
    ticket = {**PAGE, "action": "ticket"}
    d = decide_severity(edge_service=True, tiers=[ticket], subsets=[], subset_kinds=SUBSET_KINDS,
                        anomaly=None, user_visible_errors=3, attribution_support=None)  # fmt: skip
    assert d.level == "SEV-2" and "burning slowly" in d.reason
    d = decide_severity(edge_service=True, tiers=[], subsets=[], subset_kinds=SUBSET_KINDS,
                        anomaly="config drift on ledger-service", user_visible_errors=0,
                        attribution_support=None)  # fmt: skip
    assert d.level == "SEV-3" and "no measured user impact" in d.reason


def test_page_wins_over_a_subset_and_unknown_subset_kinds_are_ignored() -> None:
    canary = Subset("canary", "canary-route")
    d = decide_severity(edge_service=True, tiers=[PAGE], subsets=[canary], subset_kinds=SUBSET_KINDS,
                        anomaly=None, user_visible_errors=99, attribution_support="supported")  # fmt: skip
    assert d.level == "SEV-1"
    d = decide_severity(edge_service=True, tiers=[], subsets=[Subset("region", "x")],
                        subset_kinds=SUBSET_KINDS, anomaly=None, user_visible_errors=0,
                        attribution_support=None)  # fmt: skip
    assert d.level == "SEV-3"


def test_insufficient_evidence_is_unattributed_and_keeps_the_measured_level() -> None:
    d = decide_severity(edge_service=True, tiers=[PAGE], subsets=[], subset_kinds=SUBSET_KINDS,
                        anomaly=None, user_visible_errors=99, attribution_support="insufficient")  # fmt: skip
    assert d.level == "UNATTRIBUTED" and d.impact_severity == "SEV-1" and "tier 1" in d.reason


# ---- alert grouping -------------------------------------------------------------------------------------


def test_alerts_with_one_signature_inside_the_window_group_into_one() -> None:
    w = timedelta(seconds=120)
    alerts = [
        Alert("DET-1", T0, "UO:ledger-service"),
        Alert("DET-2", T0 + timedelta(seconds=30), "UO:ledger-service"),
        Alert("DET-3", T0 + timedelta(seconds=40), "UH:fx-rates-cache"),
        Alert("DET-4", T0 + timedelta(seconds=300), "UO:ledger-service"),  # outside the window
    ]
    groups = group_alerts(alerts, w)
    assert [(g.primary, g.related_alerts) for g in groups] == [
        ("DET-1", ["DET-2"]),
        ("DET-3", []),
        ("DET-4", []),
    ]


def test_sql_impact_store_survives_a_restart(tmp_path) -> None:
    from sqlalchemy import create_engine

    from chabagan.adapters.persistence.sqlalchemy.base import create_all
    from chabagan.adapters.persistence.sqlalchemy.repo_analysis import SqlImpacts

    url = f"sqlite:///{tmp_path / 'impact.db'}"
    engine = create_engine(url)
    create_all(engine)
    SqlImpacts(engine).add("INC-0001", "RUN-0001", {"severity": {"level": "SEV-2"}})
    again = SqlImpacts(create_engine(url))
    assert again.latest("INC-0001")["severity"]["level"] == "SEV-2"
    assert again.latest("INC-0002") is None and len(again.list("RUN-0001")) == 1
