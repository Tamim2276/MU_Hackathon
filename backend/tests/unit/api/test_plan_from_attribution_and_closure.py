"""Attribution -> plan with the plan catalogue's names, closure/escalate/resume/evidence-bundle, readiness.

A: plan from `{}` -> approve -> execute -> verify -> 409 before verification, RESOLVED after.
G: plan from `{}` is refused (self-heal owner) -> ESCALATED -> resume.
H: the failed roll back is refused (value guard) -> ESCALATED, no retry.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from chabagan.domain.attribution.mechanisms import PLAN_MECHANISM, plan_mechanism
from chabagan.domain.safety import Mechanism
from chabagan.entrypoints.api.app import create_app
from chabagan.entrypoints.worker.loops.attribution import assess_new, attribute_new
from chabagan.entrypoints.worker.loops.tail import extend_tails
from tests.unit.slo.test_indicators_and_detector import _container, _replay_to_end, detect_all

SRE = {"X-Actor": "demo-sre", "X-Role": "sre_oncall"}


def _incident(scenario: str):
    c = _container()
    run_id = _replay_to_end(c, scenario, "corrected")
    attribute_new(c)
    assess_new(c)
    inc = next(r.incident_id for r in c.get("detections").list(run_id) if r.incident_id)
    return c, run_id, inc, TestClient(create_app(container=c))


def test_every_catalogue_mechanism_maps_to_a_plan_mechanism() -> None:
    names = {m.value for m in Mechanism}
    assert set(PLAN_MECHANISM.values()) <= names
    assert plan_mechanism("ATTRIBUTED", "pod", []) == "pod_crash_loop"
    assert plan_mechanism("NEEDS_REVIEW", "change", ["retries_raised"]) == "insufficient_evidence"
    assert plan_mechanism("ATTRIBUTED", "change", ["unknown"]) == "insufficient_evidence"


def test_a_plan_from_the_attribution_then_close_only_after_verification() -> None:
    c, run_id, inc, client = _incident("A")
    att = c.get("attributions").latest(inc)
    assert att["mechanisms"] and att["plan_request"]["mechanism"] == "pool_limit_lowered"
    assert att["plan_request"]["target"] == f"{att['object_kind']}/{att['object_name']}"

    r = client.post(f"/incidents/{inc}/plans", json={}, headers=SRE)
    assert r.status_code == 201, r.json()
    plan = r.json()
    act = plan["actions"][0]
    assert plan["status"] == "awaiting_approval" and act["type"] == "set_field"

    r = client.post(
        f"/incidents/{inc}/approvals",
        headers=SRE,
        json={"plan_id": plan["id"], "decision": "approved", "args_hash": act["args_hash"]},
    )
    assert r.status_code == 200, r.json()
    r = client.post(
        f"/incidents/{inc}/actions", json={"action_id": act["id"]}, headers={**SRE, "Idempotency-Key": "k1"}
    )
    assert r.status_code == 202, r.json()
    c.get("dispatcher").run_once(worker_id="test", topics=None)

    early = client.post(f"/incidents/{inc}/closure", json={"note": "too early"}, headers=SRE)
    assert early.status_code == 409 and early.json()["error"] == "VERIFICATION_MISSING"

    for _ in range(15):
        c.get("replay").tick(run_id)
        extend_tails(c)
        detect_all(c)
        c.get("verifier").run_once()
        r = client.post(f"/incidents/{inc}/closure", json={"note": "recovered"}, headers=SRE)
        if r.status_code == 200:
            break
    assert r.status_code == 200 and r.json()["status"] == "RESOLVED"
    # the closure states the error budget this incident consumed (plan 4.13), also in the event history
    budget = r.json()["budget"]
    assert budget["consumed"] == pytest.approx(1.6547, abs=0.001)  # detection 1.6435 + errors to the fix
    assert budget["consumed"] + budget["remaining"] == pytest.approx(100)
    events = c.get("incident_service").history(inc)
    resolved = [e for e in events if e.event_type.value == "incident_resolved"]
    assert resolved and resolved[0].payload["budget"]["consumed"] > 0  # failed requests, kept on the event
    assert client.post(f"/incidents/{inc}/closure", json={}, headers={"X-Role": "viewer"}).status_code == 403


def test_d_revert_writes_the_exact_field_path_and_verifies() -> None:
    """Regression: the claim says `http[].retries.attempts`; the revert must write the live `http[0]` key."""
    c, run_id, inc, client = _incident("D")
    req = c.get("attributions").latest(inc)["plan_request"]
    assert [ch["field"] for ch in req["changes"]] == ["http[0].retries.attempts"]
    plan = client.post(f"/incidents/{inc}/plans", json={}, headers=SRE).json()
    act = next(a for a in plan["actions"] if a["type"] == "set_field")
    body = {
        "plan_id": plan["id"],
        "action_id": act["id"],
        "decision": "approved",
        "args_hash": act["args_hash"],
    }
    assert client.post(f"/incidents/{inc}/approvals", headers=SRE, json=body).status_code == 200
    r = client.post(
        f"/incidents/{inc}/actions", json={"action_id": act["id"]}, headers={**SRE, "Idempotency-Key": "d1"}
    )
    assert r.status_code == 202, r.json()
    c.get("dispatcher").run_once(worker_id="test", topics=None)
    assert c.get("world_state").snapshot(run_id)["VirtualService/payments-to-ledger"] == {
        "http[0].retries.attempts": "0"
    }
    for _ in range(15):
        c.get("replay").tick(run_id)
        extend_tails(c)
        detect_all(c)
        c.get("verifier").run_once()
        if c.get("incident_service").get(inc)["recovery_verified"]:
            break
    assert client.post(f"/incidents/{inc}/closure", json={}, headers=SRE).json()["status"] == "RESOLVED"


def test_g_plan_is_refused_escalates_and_can_resume() -> None:
    _, _, inc, client = _incident("G")
    r = client.post(f"/incidents/{inc}/plans", json={}, headers=SRE)
    assert r.status_code == 201 and r.json()["status"] == "refused"
    assert client.get(f"/incidents/{inc}", headers=SRE).json()["status"] == "ESCALATED"
    r = client.post(f"/incidents/{inc}/resume", json={"reason": "changed it in Git"}, headers=SRE)
    assert r.status_code == 200 and r.json()["status"] == "PLANNING"


def test_h_failed_rollback_is_not_retried_and_escalates_with_the_evidence_bundle() -> None:
    c, _, inc, client = _incident("H")
    r = client.post(f"/incidents/{inc}/plans", json={}, headers=SRE)
    assert r.status_code == 201 and r.json()["status"] == "refused"
    refusals = [v for v in r.json()["actions"][0]["verdicts"] if v["outcome"] == "refuse"]
    assert [v["guard"] for v in refusals] == ["value_sanity"]
    detail = client.get(f"/incidents/{inc}", headers=SRE).json()
    assert detail["status"] == "ESCALATED" and "value_sanity" in detail["escalation_reasons"][0]

    # no retry loop: another plan is refused while a human owns it
    again = client.post(f"/incidents/{inc}/plans", json={}, headers=SRE)
    assert again.status_code == 409 and again.json()["error"] == "INVALID_TRANSITION"

    bundle = client.get(f"/incidents/{inc}/evidence-bundle").json()
    assert bundle["incident"]["status"] == "ESCALATED"
    assert bundle["attribution"]["reason"].startswith("failed remediation")
    assert bundle["plans"][0]["status"] == "refused" and bundle["history"] and bundle["impact"]
    assert client.get("/system/status").status_code == 200
    assert client.get(f"/history/{inc}").status_code == 200


def test_a_cause_under_review_gets_no_automatic_plan() -> None:
    c, run_id, inc, client = _incident("H")
    body = {**c.get("attributions").latest(inc), "decision": "NEEDS_REVIEW", "missing": ["spans"]}
    c.get("attributions").add(inc, run_id, body)
    r = client.post(f"/incidents/{inc}/plans", json={}, headers=SRE)
    assert r.status_code == 422 and "no automatic plan" in r.json()["message"]
    assert client.get(f"/incidents/{inc}/evidence-bundle").json()["missing"] == ["spans"]
    assert client.post(f"/incidents/{inc}/escalate", json={"reason": ""}, headers=SRE).status_code == 422


def test_readyz_and_system_status() -> None:
    client = TestClient(create_app(container=_container()))
    r = client.get("/readyz")
    assert r.status_code == 200 and r.json()["status"] == "ready"
    status = client.get("/system/status").json()
    assert status["read_only"] is False and "outbox" in status and "app_version" in status


def test_incident_header_names_which_reasoning_adapter_answered() -> None:
    """§7: the header says which model wrote the attribution (rules here: no Gemini key in tests)."""
    _, _, inc, client = _incident("A")
    processing = client.get(f"/incidents/{inc}", headers=SRE).json()["processing"]
    assert processing["answered_by"] == "rules"
