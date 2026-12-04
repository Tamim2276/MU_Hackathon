"""R9 / 14C (Y9): joins with gaps, orphan CLIENT spans, query text on evidence, query budget, failover.

ET-80, ET-81, ET-83, ET-84, ET-98a.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from chabagan.adapters.config.settings import Settings
from chabagan.application.usecases.analysis.replay import StartRun
from chabagan.domain.attribution.joins import correlate
from chabagan.domain.telemetry.models import LogLine
from chabagan.entrypoints.wiring import build
from chabagan.entrypoints.worker.loops.attribution import attribute_new
from chabagan.entrypoints.worker.loops.detector import detect_all
from tests.unit.slo.test_indicators_and_detector import REPO, _container, _replay_to_end

SVC = "payments-api"


def _advanced(c, scenario: str) -> str:
    entry = next(e for e in c.get("fixtures").entries() if e.scenario == scenario)
    return c.get("replay").start(StartRun(scenario, entry.reading)).id


def _data(c, run_id: str):
    run = c.get("run_repository").get(run_id)
    spans = c.get("trace_query").spans(run_id, run.window_start, run.window_end).items
    logs = c.get("log_query").logs(run_id, run.window_start, run.window_end).items
    return logs, spans


def test_et80_i_orphan_client_span_is_detected_and_reported() -> None:
    c = _container()
    run_id = _advanced(c, "I")
    logs, spans = _data(c, run_id)
    corr = correlate(logs, spans)
    orphan_upstreams = {o.upstream for o in corr.orphans}
    assert orphan_upstreams == {
        "ledger-service"
    }  # the call never reached ledger: rejected on the caller side
    assert all("UO" in o.note for o in corr.orphans)
    assert corr.uninstrumented  # calls to a service with no server spans are not called orphans

    detect_all(c)
    attribute_new(c)
    inc = next(d.incident_id for d in c.get("detections").list(run_id) if d.kind == "burn")
    items = c.get("attributions").latest(inc)["evidence"]
    assert any(i["kind"] == "span" and "orphan CLIENT span" in i["label"] for i in items)


def test_et81_a_log_trace_id_with_no_span_is_a_gap_not_no_problem() -> None:
    c = _container()
    run_id = _advanced(c, "I")
    logs, spans = _data(c, run_id)
    lonely = replace(logs[0], ref="LOG-X", trace_id="f" * 32)
    corr = correlate([*logs, lonely], spans)
    gap = next(g for g in corr.gaps if g.ref == "LOG-X")
    assert "a gap, not 'no problem'" in gap.note and gap.query == '{ trace:id = "' + "f" * 32 + '" }'
    joined = {log for log, _, _ in corr.joined}
    assert {x.ref for x in logs if x.trace_id} <= joined


def test_request_id_joins_when_there_is_no_trace_id() -> None:
    c = _container()
    run_id = _advanced(c, "I")
    logs, spans = _data(c, run_id)
    tagged = replace(spans[0], attributes={**spans[0].attributes, "x-request-id": "req-1"})
    line = LogLine("", "LOG-R", datetime(2026, 12, 2, tzinfo=UTC), SVC, "error", "boom", request_id="req-1")
    corr = correlate([line], [tagged, *spans[1:]])
    assert ("LOG-R", tagged.ref, "request_id") in corr.joined


def test_et84_every_evidence_item_carries_its_query_text() -> None:
    for scenario, advanced in (("A", False), ("I", True)):
        c = _container()
        run_id = _advanced(c, scenario) if advanced else _replay_to_end(c, scenario, "corrected")
        detect_all(c)
        attribute_new(c)
        incidents = [d.incident_id for d in c.get("detections").list(run_id) if d.incident_id]
        for inc in incidents:
            for item in c.get("attributions").latest(inc)["evidence"]:
                assert item["query"].strip(), (scenario, item)


def test_et83_one_cycle_stays_within_the_query_budget_and_records_the_count() -> None:
    c = _container()
    run_id = _replay_to_end(c, "A", "corrected")
    attribute_new(c)
    att_use = c.get("attribute_cause")
    budget = att_use.last_budget
    assert budget is not None and budget.used <= budget.limit == 50 and not budget.skipped
    inc = next(d.incident_id for d in c.get("detections").list(run_id) if d.incident_id)
    notes = c.get("attributions").latest(inc)["notes"]
    assert any(n.startswith("analysis of A:") and "queries in" in n for n in notes)

    att_use.max_queries = 2  # a tight budget: the rest is skipped and recorded, never sent
    att = att_use.analyse(inc, run_id, SVC)
    assert att_use.last_budget.used == 2 and att_use.last_budget.skipped
    assert any("skipped:" in n for n in att.notes)


def _settings(**flags) -> Settings:
    return Settings(
        _env_file=None,
        database_url="memory://",
        config_dir=str(REPO / "config"),
        fixtures_dir=str(REPO / "fixtures"),
        **flags,
    )


def test_et98a_request_path_down_fails_over_to_metrics_and_records_it() -> None:
    c = build(_settings(fault_request_path_down=True))
    run_id = _replay_to_end(c, "A", "corrected")
    snap = c.get("indicator_evaluator").evaluate(run_id, SVC)
    assert snap.path == "metrics" and 1 in snap.fired_tiers
    assert snap.other_path["available"] is False and "FAULT_REQUEST_PATH_DOWN" in snap.other_path["reason"]
    events = [e for e in c.get("event_publisher_fallback").events if e.event_type == "telemetry_failover"]
    assert events and events[-1].after == {"path": "metrics"}
    assert [d.kind for d in c.get("detections").list(run_id)] == ["burn"]  # analysis carried on

    healthy = build(_settings())
    rid = _replay_to_end(healthy, "A", "corrected")
    assert healthy.get("indicator_evaluator").evaluate(rid, SVC).path == "requests"


def test_et98a_both_paths_down_stops_analysis_with_a_recorded_reason() -> None:
    c = build(_settings(fault_request_path_down=True))
    run = c.get("replay").start(StartRun("A", "corrected"))  # clock at window start: no metric window yet
    snap = c.get("indicator_evaluator").evaluate(run.id, SVC)
    assert snap.path == "none" and snap.decision["stopped"] is True
    assert "analysis stopped" in snap.decision["reason"]
    detect_all(c)
    assert c.get("detections").list(run.id) == []  # nothing opened on a stopped analysis
