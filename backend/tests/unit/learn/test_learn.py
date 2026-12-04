"""Y10 (R14, 14D-5): calibration maths (ET-93), corrections reuse (ET-92), scenario report (ET-105)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chabagan.domain.learn.calibration import Label, calibrate, judge, labels_from
from chabagan.domain.learn.corrections import Correction, first_match, validate
from chabagan.domain.learn.scenario_report import build, markdown
from chabagan.domain.shared.errors import ValidationFailed
from chabagan.entrypoints.api.app import create_app
from chabagan.entrypoints.wiring.analysis import container_dep
from chabagan.entrypoints.worker.loops.attribution import attribute_new
from tests.unit.slo.test_indicators_and_detector import _container, _replay_to_end

ROOT = Path(__file__).resolve().parents[4]
LABELS = ROOT / "backend" / "tests" / "acceptance" / "our_labels.json"
SRE = {"X-Actor": "demo-sre", "X-Role": "sre_oncall"}
T0 = datetime(2026, 12, 2, 20, 5, tzinfo=UTC)


def _att(decision: str, kind: str | None = None, name: str | None = None) -> dict:
    return {"decision": decision, "object_kind": kind, "object_name": name}


# ---------- ET-93 calibration maths on a small labelled set ----------


def test_et93_precision_abstention_and_evidence_validity_on_a_small_labelled_set() -> None:
    dr = Label("A/x", "attributed", "DestinationRule", "ledger-service")
    pod = Label("E/x", "attributed", "Pod", "payments-api-", name_is_prefix=True)
    none = Label("P/x", "abstain")
    judged = [
        judge("INC-1", "A/x", _att("ATTRIBUTED", "DestinationRule", "ledger-service"), dr),  # right
        judge("INC-2", "A/x", _att("ATTRIBUTED", "DestinationRule", "ledger-service-canary"), dr),  # wrong
        judge("INC-3", "E/x", _att("ATTRIBUTED", "Pod", "payments-api-7d9f-x4k2p"), pod),  # right (prefix)
        judge("INC-4", "P/x", _att("UNATTRIBUTED"), none),  # right abstention
        judge("INC-5", "A/x", _att("UNATTRIBUTED"), dr),  # wrong abstention: there was a cause
        judge("INC-6", None, _att("ATTRIBUTED", "X", "y"), None),  # no ground truth: left out
    ]
    links = [
        ("INC-1", "MET-1", True),
        ("INC-1", "LOG-2", True),
        ("INC-2", "SPN-9", False),
        ("INC-3", "C", True),
    ]
    out = calibrate(judged, links)
    assert out["attribution_precision"] == {"value": 0.6667, "correct": 2, "attributions": 3}
    assert out["correct_abstention"] == {"value": 0.5, "correct": 1, "abstentions": 2}
    assert out["evidence_path_validity"]["value"] == 0.75
    assert out["evidence_path_validity"]["broken"] == ["INC-2:SPN-9"]
    assert out["unlabelled"] == 1


def test_operator_decision_outranks_the_label_and_empty_sets_give_none() -> None:
    dr = Label("A/x", "attributed", "DestinationRule", "ledger-service")
    right = _att("ATTRIBUTED", "DestinationRule", "ledger-service")
    assert judge("I", "A/x", right, dr, operator="corrected").correct is False
    assert judge("I", "A/x", right, dr, operator="confirmed").truth == "operator"
    empty = calibrate([], [])
    assert (
        empty["attribution_precision"]["value"] is None and empty["evidence_path_validity"]["value"] is None
    )


def test_labels_file_covers_a_to_h_in_both_readings() -> None:
    labels = labels_from(json.loads(LABELS.read_text(encoding="utf-8")))
    assert {f"{s}/{r}" for s in "ABCDEFGH" for r in ("part1", "corrected")} <= set(labels)
    assert all(lab.expect in ("attributed", "abstain") for lab in labels.values())
    with pytest.raises(ValueError):
        Label.from_mapping("X/y", {"expect": "maybe"})


# ---------- corrections: pure rules ----------


def _cor(cid: str, pattern: str, minutes: int = 0, active: bool = True) -> Correction:
    at = T0.replace(minute=5 + minutes)
    return Correction(cid, "INC-1", "intent", pattern, "deliberate", "sre", "sre_oncall", "why", at, active)


def test_first_matching_active_correction_wins_case_insensitively() -> None:
    cs = [
        _cor("COR-0002", "freeze", 2),
        _cor("COR-0001", "during FREEZE", 1),
        _cor("COR-0003", ".*", 0, False),
    ]
    assert first_match(cs, "cap pool during freeze").id == "COR-0001"
    assert first_match(cs, "unrelated") is None


def test_a_correction_needs_a_valid_pattern_intent_and_rationale() -> None:
    validate("during freeze", "deliberate", "agreed in the review")
    for args in (
        ("(", "deliberate", "r"),
        ("x", "maybe", "r"),
        ("x", "deliberate", "  "),
        ("", "mistake", "r"),
    ):
        with pytest.raises(ValidationFailed):
            validate(*args)


# ---------- ET-92: a correction on one incident changes a later decision and is cited ----------


def _client(c) -> TestClient:
    app = create_app(container=c)
    app.dependency_overrides[container_dep] = lambda: c
    return TestClient(app)


def _attributed(c, scenario: str = "A", reading: str = "corrected") -> dict:
    run_id = _replay_to_end(c, scenario, reading)
    attribute_new(c)
    return c.get("attributions").list(run_id)[-1]


def _message(c, att: dict) -> str:
    """The claimed change's message, read through the evidence reader (what the operator sees)."""
    change = c.get("evidence_reader").item(att["run_id"], att["change_ref"])["item"]
    assert change.message
    return str(change.message)


def test_et92_a_correction_changes_a_later_intent_judgement_and_the_decision_cites_it() -> None:
    c = _container()
    client = _client(c)
    first = _attributed(c)
    assert first["intent"]["intent"] != "deliberate" and first["influenced_by"] == []
    words = _message(c, first).split()[:3]  # the operator's pattern: words of that change's message
    pattern = re.escape(" ".join(words))
    r = client.post(
        "/corrections",
        json={"incident_id": first["incident_id"], "pattern": pattern, "intent": "deliberate",
              "rationale": "capped on purpose during the freeze"},
        headers=SRE,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    cor = r.json()
    assert cor["id"].startswith("COR-") and cor["actor"] == "demo-sre" and cor["before"] == "unclear"

    later = _attributed(c)  # the same kind of change again, a later incident
    assert later["incident_id"] != first["incident_id"]
    assert later["intent"]["intent"] == "deliberate"
    assert later["influenced_by"] == [cor["id"]]
    assert any(cor["id"] in reason for reason in later["intent"]["reasons"])

    [listed] = client.get("/corrections").json()
    assert [x["incident_id"] for x in listed["reused_by"]] == [later["incident_id"]]


def test_correction_api_rules() -> None:
    c = _container()
    client = _client(c)
    att = _attributed(c)
    body = {"incident_id": att["incident_id"], "pattern": "x", "intent": "mistake", "rationale": "r"}
    assert client.post("/corrections", json=body).status_code == 403  # viewer: no role
    owner = {"X-Actor": "owner", "X-Role": "service_owner"}
    assert client.post("/corrections", json=body, headers=owner).status_code == 201
    assert client.post("/corrections", json=body | {"pattern": "("}, headers=SRE).status_code == 422
    assert (
        client.post("/corrections", json=body | {"incident_id": "INC-9999"}, headers=SRE).status_code == 404
    )


# ---------- GET /calibration on real runs ----------


def test_calibration_endpoint_on_a_real_run_then_an_operator_correction_counts_against_it() -> None:
    c = _container()
    client = _client(c)
    att = _attributed(c)
    body = client.get("/calibration").json()
    assert body["labels"] >= 16
    assert body["attribution_precision"] == {"value": 1.0, "correct": 1, "attributions": 1}
    validity = body["evidence_path_validity"]
    assert validity["links"] > 0 and validity["value"] == 1.0 and validity["broken"] == []
    [j] = body["judged"]
    assert (j["truth"], j["key"]) == ("label", "A/corrected")

    svc = c.get("incident_service")
    svc.correct_attribution(
        att["incident_id"],
        {"id": att["id"], "object_name": "ledger-service-canary",
         "changes": [{"field": "spec.subsets", "previous": "v41", "current": "v42"}],
         "ruled_out": [{"candidate": "ledger-service", "reason": "operator"}]},
        actor="demo-sre", role="sre_oncall", rationale="the canary was the cause",
    )  # fmt: skip
    after = client.get("/calibration").json()
    assert after["attribution_precision"]["value"] == 0.0 and after["judged"][0]["truth"] == "operator"


# ---------- ET-105 report shape (the full replay runs in tests/acceptance) ----------


def test_et105_report_has_one_row_per_scenario_and_reading_and_lists_disagreements() -> None:
    labels = labels_from(json.loads(LABELS.read_text(encoding="utf-8")))
    rows = [
        {"scenario": "A", "reading": "corrected", "incident": "INC-1", "severity": "SEV-1",
         "decision": "ATTRIBUTED", "cause": "DestinationRule/ledger-service", "plan": "awaiting_approval",
         "final_status": "RESOLVED", "outcome": "fixed, verified, closed"},
        {"scenario": "G", "reading": "corrected", "incident": "INC-2", "severity": "SEV-1",
         "decision": "ATTRIBUTED", "cause": "DestinationRule/ledger-service", "plan": "awaiting_approval",
         "final_status": "RESOLVED", "outcome": "fixed"},
        {"scenario": "Z", "reading": "corrected", "incident": None},
    ]  # fmt: skip
    report = build(rows, labels)
    assert [(r["scenario"], r["matches"]) for r in report] == [("A", True), ("G", False), ("Z", None)]
    g = report[1]
    assert "plan: expected refused, got awaiting_approval" in g["mismatches"]
    assert "final_status: expected ESCALATED, got RESOLVED" in g["mismatches"]
    md = markdown(report, "# t")
    assert md.count("\n| ") == 4 and "Disagreements with Appendix A" in md and "| NO |" in md
