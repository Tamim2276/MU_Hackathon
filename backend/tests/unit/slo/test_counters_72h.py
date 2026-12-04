"""R8 (Y7): 72 h of 1-minute counters — resets, gaps, breakdowns, real windows, latency, merchant,
low-traffic guard, no-data, export. ET-71…ET-79.

Expected numbers live only here; the code reads every series, route and merchant from the data.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import yaml
from fastapi.testclient import TestClient

from chabagan.application.usecases.analysis.replay import StartRun
from chabagan.domain.slo.counter_sli import availability
from chabagan.domain.slo.counters import Minutes, aggregate_only, increase, step_deltas
from chabagan.domain.telemetry.models import CounterSeries
from chabagan.entrypoints.api.app import create_app
from chabagan.entrypoints.wiring.analysis import container_dep
from chabagan.entrypoints.worker.loops.detector import detect_all
from tests.unit.slo.test_indicators_and_detector import _container

SVC = "payments-api"
ADVANCED = ["I", "J", "K", "L", "M", "N", "O", "P", "Q"]


def _run(c, scenario: str) -> str:
    entry = next(e for e in c.get("fixtures").entries() if e.scenario == scenario)
    return c.get("replay").start(StartRun(scenario, entry.reading)).id


@pytest.fixture(scope="module")
def c():
    return _container()


def _series(c, run_id: str):
    return c.get("counter_evaluator").series(run_id)[0]


# ---- ET-71 / ET-72 / ET-73: counter maths -----------------------------------------------------------


def test_et71_counter_reset_adds_the_new_value() -> None:
    inc = increase([10, 20, 5, 15])
    assert inc.value == 25 and inc.resets == 1 and inc.missing_points == 0
    assert step_deltas([10, 20, 5, 15]) == [0.0, 10, 5, 10]


def test_et72_scrape_gap_is_missing_never_zero_and_windows_use_the_rest(c) -> None:
    inc = increase([1, 2, None, None, 6, 7])
    assert inc.value == 2 and inc.missing_points == 2  # pairs touching a null are skipped
    m = Minutes.of_counter(
        CounterSeries("", "x", {}, "counter", datetime(2026, 1, 1), 60, [1, 2, None, None, 6, 7])
    )
    total, with_data, missing = m.window(5, 6)
    assert (total, with_data, missing) == (2.0, 3, 3) and m.gaps() == [(2, 4)]

    run_id = _run(c, "I")
    snap = c.get("counter_evaluator").evaluate(run_id, SVC)
    gaps = [g for g in snap.gaps if g.startswith("scrape gap")]
    assert gaps and "never zero errors" in gaps[0]
    day = next(t for t in snap.tiers if t.long == timedelta(days=1))
    assert "partial data" in day.note  # the window that crosses the gap is computed from the remaining points
    detect_all(c)
    no_data = [d for d in c.get("detections").list(run_id) if d.kind == "no_data"]
    assert len(no_data) == 1 and no_data[0].severity_hint == "SEV-3"


def test_et73_breakdowns_are_never_added_into_totals(c) -> None:
    run_id = _run(c, "I")
    rows = _series(c, run_id)
    pods = [s for s in rows if "pod" in s.labels]
    assert pods and any(increase(s.values).resets for s in pods)  # the pod series carries a reset
    assert all("pod" not in s.labels and "route" not in s.labels for s in aggregate_only(rows))
    sli = availability(rows, SVC, 0.001)
    good_200 = next(
        s
        for s in aggregate_only(rows)
        if s.name == "istio_requests_total"
        and s.labels.get("reporter") == "destination"
        and s.labels.get("destination_service") == SVC
        and s.labels.get("response_code") == "200"
    )
    assert sum(v or 0 for v in sli.good.values) == pytest.approx(
        sum(v or 0 for v in step_deltas(good_200.values))
    )


# ---- ET-74 … ET-78: scenario behaviour ---------------------------------------------------------------


def test_et74_i_availability_tier_1_fires_on_real_windows(c) -> None:
    snap = c.get("counter_evaluator").evaluate(_run(c, "I"), SVC)
    assert snap.path == "counters" and 1 in snap.fired_tiers and snap.decision["severity_hint"] == "SEV-1"
    t1 = snap.tiers[0]
    assert (t1.long, t1.short) == (timedelta(hours=1), timedelta(minutes=5))
    assert t1.long_burn >= 14.4 and t1.short_burn >= 14.4


def test_et75_n_latency_fires_availability_does_not(c) -> None:
    run_id = _run(c, "N")
    ev = c.get("counter_evaluator")
    assert ev.evaluate(run_id, SVC).fired_tiers == []
    lat = ev.evaluate(run_id, SVC, kind="latency", subject="/v1/payments/charge")
    assert lat.fired_tiers and lat.totals["budgeting"] == "timeslices"
    detect_all(c)
    kinds = {(d.kind, d.subject) for d in c.get("detections").list(run_id)}
    assert ("latency", "/v1/payments/charge") in kinds and not any(k == "burn" for k, _ in kinds)


def test_et76_merchant_m1007_fires_in_every_advanced_scenario(c) -> None:
    healthy_aggregate = []
    for scenario in ADVANCED:
        run_id = _run(c, scenario)
        ev = c.get("counter_evaluator")
        snap = ev.evaluate(run_id, SVC, kind="merchant", subject="M-1007")
        assert snap.fired_tiers and snap.decision["severity_hint"] == "SEV-2", scenario
        if not ev.evaluate(run_id, SVC).fired_tiers:
            healthy_aggregate.append(scenario)
    assert healthy_aggregate  # it fires inside a healthy aggregate too (J, N)


def test_et77_payout_single_503_does_not_page(c) -> None:
    snap = c.get("counter_evaluator").evaluate(_run(c, "I"), SVC, kind="route", subject="/v1/payments/payout")
    assert snap.fired_tiers == [] and snap.decision["low_traffic_tiers"]
    assert "low traffic" in snap.decision["reason"]


def test_et78_latency_fires_at_least_8_minutes_before_the_first_uo_minute(c) -> None:
    run_id = _run(c, "latency-queueing")
    rows = _series(c, run_id)
    uo = [
        Minutes.of_counter(s)
        for s in rows
        if s.labels.get("response_flags") == "UO" and s.labels.get("response_code") == "503"
    ]
    first_uo = Minutes.total(uo, uo[0].start, uo[0].step, len(uo[0])).first_positive()
    lat = c.get("counter_evaluator").evaluate(run_id, SVC, kind="latency", subject="/v1/payments/charge")
    since = lat.decision["firing_since"]
    assert since is not None and first_uo is not None
    gap = uo[0].time_of(first_uo) - datetime.fromisoformat(since)
    assert gap >= timedelta(minutes=8)


# ---- ET-79: export ----------------------------------------------------------------------------------


def test_et79_openslo_and_prometheus_exports_parse_and_carry_the_objective(c) -> None:
    app = create_app(container=c)
    app.dependency_overrides[container_dep] = lambda: c
    client = TestClient(app)
    r = client.get(f"/slo/{SVC}/export", params={"format": "openslo"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/yaml")
    docs = list(yaml.safe_load_all(r.text))
    slos = [d for d in docs if d["kind"] == "SLO"]
    avail = slos[0]["spec"]
    assert avail["objectives"][0]["target"] == 0.999 and avail["timeWindow"][0]["duration"] == "30d"
    assert avail["budgetingMethod"] == "Occurrences"
    assert any(s["spec"]["budgetingMethod"] == "Timeslices" for s in slos)  # the latency SLO

    rules = yaml.safe_load(client.get(f"/slo/{SVC}/export", params={"format": "prometheus"}).text)
    records, alerts = rules["groups"][0]["rules"], rules["groups"][1]["rules"]
    assert {r["record"].rsplit("rate", 1)[1] for r in records} >= {"5m", "1h", "6h", "3d"}
    assert len(alerts) == 4 and " and " in alerts[0]["expr"] and alerts[0]["labels"]["severity"] == "page"
    assert client.get("/slo/nope/export").status_code == 404
