"""Raw evidence for ET-20…ET-34 (Yeaser: Y5 attribution, Y6 impact). Writes docs/evidence/raw/ET-XX-<name>.json.

Every number in a raw file comes from running the code on the fixtures here, never typed in. Each file also
records the pytest outcome of the tests that prove the same claim, the commit, the fixture seed and the time.

Run from backend/:
    ./.venv/Scripts/python ../tools/team/evidence_yeaser.py          (Windows)
    .venv/bin/python ../tools/team/evidence_yeaser.py                (Linux / macOS)
    add entry ids (e.g. `ET-26`) to rewrite only those files
"""

# ruff: noqa: E501
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
RAW = REPO / "docs" / "evidence" / "raw"
sys.path.insert(0, str(BACKEND))

from chabagan.adapters.reasoning.rules import RulesReasoning  # noqa: E402
from chabagan.application.agent.guarded_reasoning import GuardedReasoning  # noqa: E402
from chabagan.domain.attribution.candidates import search  # noqa: E402
from chabagan.domain.impact.impact import blast_radius  # noqa: E402
from chabagan.domain.impact.severity import decide_severity  # noqa: E402
from chabagan.domain.shared.serial import jsonable  # noqa: E402
from chabagan.entrypoints.worker.loops.attribution import assess_new, attribute_new  # noqa: E402
from tests.unit.attribution.test_attribute_cause import (  # noqa: E402
    _FakeModel,
    _reworded,
    _use_case,
    _Wrap,
    incident_of,
)
from tests.unit.attribution.test_candidates import change, sig_for  # noqa: E402
from tests.unit.attribution.test_ranking import run  # noqa: E402
from tests.unit.impact.test_impact import PAGE, SUBSET_KINDS, _row  # noqa: E402
from tests.unit.slo.test_indicators_and_detector import _container, _replay_to_end  # noqa: E402

TESTS = {  # ET -> pytest node-id prefixes (backend/tests/unit/...)
    "ET-20": ["attribution/test_ranking.py::test_a_pool_cut", "attribution/test_evidence.py::test_a_claim_has",
              "attribution/test_attribute_cause.py::test_a_is_attributed"],
    "ET-21": ["attribution/test_ranking.py::test_a_pool_cut", "attribution/test_attribute_cause.py::test_a_is",
              "attribution/test_evidence.py::test_corrected_a_pending"],
    "ET-22": ["attribution/test_ranking.py::test_b_canary", "impact/test_impact.py::test_b_canary",
              "attribution/test_evidence.py::test_b_cites"],
    "ET-23": ["attribution/test_ranking.py::test_c_limiter", "attribution/test_evidence.py::test_c_limiter"],
    "ET-24": ["attribution/test_ranking.py::test_d_retries", "impact/test_impact.py::test_d_amplification"],
    "ET-25": ["attribution/test_ranking.py::test_e_no_config", "attribution/test_attribute_cause.py::test_e_",
              "impact/test_impact.py::test_e_radius", "attribution/test_evidence.py::test_e_pod"],
    "ET-26": ["attribution/test_ranking.py::test_h_previous", "attribution/test_attribute_cause.py::test_h_",
              "attribution/test_candidates.py::test_h_previous",
              "attribution/test_attribute_cause.py::test_failed_remediation",
              "api/test_plan_from_attribution_and_closure.py::test_h_"],
    "ET-27": ["attribution/test_ranking.py::test_a_without_spans", "attribution/test_evidence.py::test_unattributed"],
    "ET-28": ["attribution/test_ranking.py::test_right_timing"],
    "ET-29": ["attribution/test_candidates.py::test_look_alike"],
    "ET-30": ["attribution/test_attribute_cause.py::test_rephrased_logs"],
    "ET-31": ["impact/test_impact.py::test_d_amplification"],
    "ET-32": ["impact/test_impact.py::test_et32"],
    "ET-33": ["impact/test_impact.py::test_et33"],
    "ET-34": ["impact/test_impact.py::test_a_is_sev1", "impact/test_impact.py::test_et34"],
}  # fmt: skip


def pytest_outcomes() -> dict[str, str]:
    """Run the attribution, impact and plan-from-attribution tests once; return {node id: passed|failed|skipped}."""
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp) / "junit.xml"
        subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={xml}",
             "tests/unit/attribution", "tests/unit/impact", "tests/unit/api/test_plan_from_attribution_and_closure.py"],
            cwd=BACKEND, check=False, capture_output=True,
        )  # fmt: skip
        out: dict[str, str] = {}
        for case in ET.parse(xml).getroot().iter("testcase"):
            file = case.get("classname", "").replace("tests.unit.", "").replace(".", "/") + ".py"
            state = "failed" if case.find("failure") is not None or case.find("error") is not None else "passed"
            if case.find("skipped") is not None:
                state = "skipped"
            out[f"{file}::{case.get('name')}"] = state
        return out


def decision(d: Any) -> dict[str, Any]:
    body = jsonable(d)
    claim = body.get("claim") or {}
    return {
        "status": body["status"],
        "support": body["support"],
        "cause_kind": body["cause_kind"],
        "failure_mode": body["failure_mode"],
        "subject": body.get("subject"),
        "claim": {k: claim.get(k) for k in ("object", "changes", "change_refs", "mechanisms", "signals",
                                             "timing", "times", "notes", "is_emergency")} if claim else None,
        "alternatives": [{k: a.get(k) for k in ("object", "change_refs", "changes", "invalid_values")}
                         for a in body.get("alternatives", [])],
        "ruled_out": [{"candidate": r["candidate"], "reason": r["reason"], "evidence_refs": r["evidence_refs"]}
                      for r in body.get("ruled_out", [])],
        "missing": body.get("missing"),
        "sources_searched": body.get("sources_searched"),
        "reason": body.get("reason"),
    }  # fmt: skip


def pipeline(scenario: str, reading: str) -> dict[str, Any]:
    """Replay -> detector -> attribution loop -> impact loop, through Ragib's IncidentService."""
    c = _container()
    c.provide("incident_command", lambda c: c.get("incident_service"))
    run_id = _replay_to_end(c, scenario, reading)
    attribute_new(c)
    assess_new(c)
    inc = incident_of(c, run_id)
    snap = c.get("snapshots").latest(run_id, "payments-api") or {}
    att = c.get("attributions").latest(inc) or {}
    imp = c.get("impacts").latest(inc) or {}
    incident = c.get("incident_service").get(inc)
    return {
        "scenario": scenario,
        "reading": reading,
        "run_id": run_id,
        "detections": [{"kind": r.kind, "service": r.service, "subject": r.subject, "severity_hint": r.severity_hint,
                        "summary": r.summary, "incident_id": r.incident_id}
                       for r in c.get("detections").list(run_id)],
        "snapshot": {"service": snap.get("service"), "as_of": snap.get("as_of"), "sli": snap.get("sli"),
                     "error_rate": snap.get("error_rate"), "totals": snap.get("totals"),
                     "exclusions": [{"rule_id": e["rule_id"], "removed": e["removed"]}
                                    for e in snap.get("exclusions", [])],
                     "budget": snap.get("budget"), "page": (snap.get("decision") or {}).get("page"),
                     "decision_reason": (snap.get("decision") or {}).get("reason")},
        "attribution": {k: att.get(k) for k in ("id", "decision", "support", "cause_kind", "failure_mode",
                                                 "object_kind", "object_name", "change_refs", "reason", "notes",
                                                 "produced_by")},
        "evidence": [{k: i.get(k) for k in ("kind", "ref", "role", "label", "query")}
                     for i in att.get("evidence", [])],
        "impact": imp.get("impact"),
        "severity": imp.get("severity"),
        "incident": {"id": inc, "status": incident.get("status"), "severity": incident.get("severity")},
    }  # fmt: skip


def plan_step(scenario: str, reading: str) -> dict[str, Any]:
    """POST /incidents/{id}/plans with {} (plan from the attribution), then once more: what a judge sees."""
    from fastapi.testclient import TestClient

    from chabagan.entrypoints.api.app import create_app

    c = _container()
    run_id = _replay_to_end(c, scenario, reading)
    attribute_new(c)
    assess_new(c)
    inc = incident_of(c, run_id)
    client = TestClient(create_app(container=c))
    sre = {"X-Actor": "evidence-sre", "X-Role": "sre_oncall"}
    att = c.get("attributions").latest(inc) or {}
    first = client.post(f"/incidents/{inc}/plans", json={}, headers=sre)
    plan = first.json()
    detail = client.get(f"/incidents/{inc}", headers=sre).json()
    again = client.post(f"/incidents/{inc}/plans", json={}, headers=sre)
    bundle = client.get(f"/incidents/{inc}/evidence-bundle").json()
    return {
        "incident_id": inc,
        "plan_request": att.get("plan_request"),
        "mechanisms": att.get("mechanisms"),
        "ruled_out": [r.get("candidate") for r in att.get("ruled_out", [])],
        "plan": {"http": first.status_code, "status": plan.get("status"),
                 "actions": [{"type": a.get("type"), "params": a.get("params"),
                              "verdicts": [v for v in a.get("verdicts", []) if v.get("outcome") != "pass"]}
                             for a in plan.get("actions", [])]},
        "incident_after": {"status": detail.get("status"), "escalation_reasons": detail.get("escalation_reasons")},
        "plan_again": {"http": again.status_code, "error": again.json().get("error"),
                       "message": again.json().get("message")},
        "evidence_bundle_sections": sorted(bundle),
        "system_status_http": client.get("/system/status").status_code,
        "history_http": client.get(f"/history/{inc}").status_code,
    }


def et30() -> dict[str, Any]:
    c = _container()
    run_id = _replay_to_end(c, "A", "part1")
    inc = incident_of(c, run_id)
    uc = c.get("attribute_cause")

    def short(a: Any) -> dict[str, Any]:
        return {"decision": a.decision, "support": a.support, "failure_mode": a.failure_mode,
                "target": a.target, "produced_by": a.produced_by, "reason": a.reason}  # fmt: skip

    reworded = _Wrap(uc.logs, rewrite=_reworded)
    model = GuardedReasoning([_FakeModel(), RulesReasoning()])
    return {
        "workload": "A, Part I reading; log text reworded in memory (fixtures untouched)",
        "original_logs_rules_path": short(uc.analyse(inc, run_id, "payments-api")),
        "reworded_logs_rules_path": short(_use_case(c, reworded).analyse(inc, run_id, "payments-api")),
        "reworded_logs_model_path": short(_use_case(c, reworded, model).analyse(inc, run_id, "payments-api")),
        "model_note": "model path uses a test double (fake-llm) for the LLM adapter, not Gemini or Qwen",
    }


def et29() -> dict[str, Any]:
    ev = change("EVT-1", "DestinationRule", "fx-rates-cache", "trafficPolicy.connectionPool.tcp.maxConnections",
                "200", "20")  # fmt: skip
    res = search([ev], sig_for("fx-rates-service"))
    return {
        "workload": "synthetic: calls to fx-rates-service failing; one change on DestinationRule/fx-rates-cache",
        "candidates": [jsonable(x) for x in res.candidates],
        "excluded": [jsonable(x) for x in res.excluded],
        "fixture_check": {s: decision(run(s, "corrected"))["ruled_out"] for s in ("A", "F")},
    }


def et32() -> dict[str, Any]:
    rows = [_row(i, "settlement-service") for i in range(50)] + [_row(99, "payments-api", "success")]
    edge = ["gateway-edge", "payments-api"]
    sev = decide_severity(edge_service=False, tiers=[PAGE], subsets=[], subset_kinds=SUBSET_KINDS,
                          anomaly=None, user_visible_errors=50, attribution_support="supported")  # fmt: skip
    return {
        "workload": "synthetic: 50 failing settlement-service rows, a page tier fired on that service",
        "edge_path": edge,
        "radius": jsonable(blast_radius(rows, edge_services=edge)),
        "severity": jsonable(sev),
    }


def et33() -> dict[str, Any]:
    rows = (
        [_row(i, "payments-api", route="/v1/payments/charge") for i in range(5)]
        + [_row(10, "payments-api", route="/v1/payments/status")]
        + [_row(20 + i, "ledger-service", "success") for i in range(5)]
    )
    return {
        "workload": "synthetic: payments-api failing; ledger-service in the same namespace and team, healthy",
        "radius": jsonable(blast_radius(rows, edge_services=["gateway-edge", "payments-api", "ledger-service"])),
    }


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True)
    seed = json.loads((REPO / "fixtures" / "index.json").read_text(encoding="utf-8"))["seed"]
    outcomes = pytest_outcomes()
    print(f"pytest: {sum(v == 'passed' for v in outcomes.values())}/{len(outcomes)} passed")

    pipes = {(s, r): pipeline(s, r) for s in "ABCDEH" for r in ("part1", "corrected")}
    rank = {(s, r): decision(run(s, r)) for s in "ABCDEH" for r in ("part1", "corrected")}
    both = lambda s: {r: rank[(s, r)] for r in ("part1", "corrected")}  # noqa: E731
    files: dict[str, tuple[str, dict[str, Any]]] = {
        "ET-20": ("a-part1-attribution", {"ranking": rank[("A", "part1")], "pipeline": pipes[("A", "part1")]}),
        "ET-21": ("a-corrected-both-fields", {"ranking": rank[("A", "corrected")],
                                              "pipeline": pipes[("A", "corrected")]}),
        "ET-22": ("b-canary-sev2", {"ranking": both("B"), "pipeline": {r: pipes[("B", r)]
                                                                       for r in ("part1", "corrected")}}),
        "ET-23": ("c-limiter-shed", {"ranking": both("C"), "pipeline": {r: pipes[("C", r)]
                                                                        for r in ("part1", "corrected")}}),
        "ET-24": ("d-retries-budget", {"ranking": both("D"), "pipeline": {r: pipes[("D", r)]
                                                                          for r in ("part1", "corrected")}}),
        "ET-25": ("e-pod-radius", {"ranking": both("E"), "pipeline": {r: pipes[("E", r)]
                                                                      for r in ("part1", "corrected")}}),
        "ET-26": ("h-invalid-previous", {"ranking": both("H"), "pipeline": {r: pipes[("H", r)]
                                                                            for r in ("part1", "corrected")},
                                         "plan": {r: plan_step("H", r) for r in ("part1", "corrected")}}),
        "ET-27": ("a-missing-sources", {"workload": "A corrected with spans, logs and change events removed",
                                        "ranking": decision(run("A", "corrected", drop=("span", "log", "change")))}),
        "ET-28": ("a-signal-absent", {"workload": "A corrected with every metric value set to 0",
                                      "ranking": decision(run("A", "corrected", signals_zero=True))}),
        "ET-29": ("other-object-not-cause", et29()),
        "ET-30": ("rephrased-logs", et30()),
        "ET-31": ("d-amplification", {r: {"impact": pipes[("D", r)]["impact"],
                                          "snapshot_totals": pipes[("D", r)]["snapshot"]["totals"]}
                                      for r in ("part1", "corrected")}),
        "ET-32": ("off-edge-not-sev1", et32()),
        "ET-33": ("radius-not-widened", et33()),
        "ET-34": ("severity-reason", {f"{s}-{r}": pipes[(s, r)]["severity"]
                                      for s in "ABDEH" for r in ("part1", "corrected")}),
    }  # fmt: skip
    stamp = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    only = set(sys.argv[1:])  # e.g. ET-26: rewrite only these entries
    for et, (name, observed) in files.items():
        if only and et not in only:
            continue
        tests = {k: v for k, v in outcomes.items() if any(k.startswith(p) for p in TESTS[et])}
        body = {"id": et, "generated_at": stamp, "commit": commit.stdout.strip(), "seed": seed,
                "tests": tests, "observed": observed}  # fmt: skip
        path = RAW / f"{et}-{name}.json"
        path.write_text(json.dumps(body, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8", newline="\n")
        bad = [k for k, v in tests.items() if v != "passed"]
        print(f"{path.relative_to(REPO)}  tests={len(tests)}  not passed={bad}")


if __name__ == "__main__":
    main()
