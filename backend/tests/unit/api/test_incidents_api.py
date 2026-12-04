"""Incidents, attribution and history API (R2 S4): §12 error bodies, 6.2 roles, 6.5 shapes."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient

from chabagan.adapters.config.settings import Settings
from chabagan.application.ports.incidents import Detection
from chabagan.application.usecases.decision.incidents import IncidentService
from chabagan.domain.shared.errors import ErrorCode
from chabagan.entrypoints.api.app import create_app
from chabagan.entrypoints.api.errors import STATUS_FOR_CODE
from chabagan.entrypoints.api.security import ROLE_PERMISSIONS, roles_with
from chabagan.entrypoints.wiring import Container
from chabagan.entrypoints.wiring import decision as decision_wiring

SRE = {"X-Actor": "demo-sre", "X-Role": "sre_oncall"}
OWNER = {"X-Actor": "demo-owner", "X-Role": "service_owner"}
MANAGER = {"X-Actor": "demo-manager", "X-Role": "eng_manager"}


@dataclass
class Change:
    field: str
    previous: str
    current: str


@dataclass
class RuledOut:
    candidate: str
    reason: str


@dataclass
class Attribution:
    id: str
    object_name: str
    changes: list[Change]
    ruled_out: list[RuledOut] = field(
        default_factory=lambda: [RuledOut("notification-config", "no overflow")]
    )


def detection(group_key: str = "payments-api:burn", service: str = "payments-api") -> Detection:
    return Detection(
        run_id="RUN-0001",
        service=service,
        kind="burn",
        group_key=group_key,
        subject=None,
        snapshot={"sli": 0.858},
        severity_hint="SEV-1",
        summary="payments-api user-visible errors 14.2%",
        related_alerts=[],
    )


@pytest.fixture
def container() -> Container:
    c = Container()
    decision_wiring.register(c, Settings(database_url="memory://"))
    return c


@pytest.fixture
def svc(container: Container) -> IncidentService:
    return container.get("incident_service")


@pytest.fixture
def client(container: Container) -> TestClient:
    return TestClient(create_app(container=container))


@pytest.fixture
def attributed(svc: IncidentService) -> str:
    incident_id = svc.report_detection(detection())
    svc.propose_attribution(
        incident_id,
        Attribution("ATT-0001", "ledger-service", [Change("maxConnections", "200", "20")]),
        actor="analysis",
    )
    return incident_id


# ---------- error mapping and roles ----------


def test_every_error_code_has_an_http_status() -> None:
    assert set(STATUS_FOR_CODE) == set(ErrorCode)
    assert STATUS_FOR_CODE[ErrorCode.NOT_FOUND] == 404
    assert STATUS_FOR_CODE[ErrorCode.FORBIDDEN] == 403
    assert STATUS_FOR_CODE[ErrorCode.VERIFICATION_MISSING] == 409
    assert STATUS_FOR_CODE[ErrorCode.READ_ONLY_MODE] == 503


def test_permission_matrix_matches_section_6_2() -> None:
    assert roles_with("confirm_attribution") == ["platform_engineer", "service_owner", "sre_oncall"]
    assert roles_with("change_severity") == ["eng_manager", "platform_engineer", "sre_oncall"]
    assert roles_with("close_incident") == ["platform_engineer", "sre_oncall"]
    assert roles_with("change_slo_config") == ["platform_engineer"]
    assert ROLE_PERMISSIONS["agent"] == frozenset()


def test_responses_carry_request_instance_and_version_headers(client: TestClient) -> None:
    response = client.get("/incidents")
    assert response.headers["X-Request-Id"]
    assert response.headers["X-Instance-Id"]
    assert response.headers["X-App-Version"]


def test_unknown_role_is_a_validation_error_naming_the_header(client: TestClient) -> None:
    response = client.get("/incidents", headers={"X-Role": "superuser"})
    assert response.status_code == 422
    assert response.json()["error"] == "VALIDATION_FAILED"
    assert "X-Role" in response.json()["message"]


# ---------- GET /incidents ----------


def test_list_and_filters(client: TestClient, svc: IncidentService) -> None:
    first = svc.report_detection(detection())
    svc.report_detection(detection(group_key="ledger:burn", service="ledger-service"))
    rows = client.get("/incidents").json()
    assert [r["id"] for r in rows] == ["INC-0002", "INC-0001"]  # newest first
    assert [r["id"] for r in client.get("/incidents", params={"service": "payments-api"}).json()] == [first]
    assert client.get("/incidents", params={"status": "RESOLVED"}).json() == []
    assert len(client.get("/incidents", params={"severity": "SEV-1", "run_id": "RUN-0001"}).json()) == 2


# ---------- GET /incidents/{id} ----------


def test_incident_detail_shape(client: TestClient, attributed: str) -> None:
    body = client.get(f"/incidents/{attributed}").json()
    assert body["id"] == attributed
    assert body["status"] == "ATTRIBUTED"
    assert body["processing"] == {
        "state": "queued",
        "ai_status": "ok",
        "answered_by": None,
        "fallback_from": None,
    }
    assert body["attribution"]["id"] == "ATT-0001"
    for key in ("summary", "severity", "severity_reason", "opened_at", "updated_at", "executions"):
        assert key in body
    assert body["opened_at"].endswith("Z")


def test_unknown_incident_is_404_with_section_12_body(client: TestClient) -> None:
    response = client.get("/incidents/INC-9999")
    assert response.status_code == 404
    body = response.json()
    assert body["error"] == "NOT_FOUND" and "INC-9999" in body["message"] and body["detail"]


# ---------- PATCH /incidents/{id} ----------


def test_patch_severity_needs_a_reason(client: TestClient, attributed: str) -> None:
    response = client.patch(f"/incidents/{attributed}", json={"severity": "SEV-2"}, headers=SRE)
    assert response.status_code == 422
    assert response.json()["error"] == "VALIDATION_FAILED"
    assert "reason" in response.json()["message"]


def test_patch_severity_with_reason(client: TestClient, attributed: str) -> None:
    response = client.patch(
        f"/incidents/{attributed}", json={"severity": "SEV-2", "reason": "one merchant only"}, headers=MANAGER
    )
    assert response.status_code == 200
    assert (response.json()["severity"], response.json()["severity_reason"]) == ("SEV-2", "one merchant only")


def test_patch_severity_forbidden_names_permission_and_roles(client: TestClient, attributed: str) -> None:
    response = client.patch(
        f"/incidents/{attributed}", json={"severity": "SEV-2", "reason": "x"}, headers=OWNER
    )
    assert response.status_code == 403
    body = response.json()
    assert body["error"] == "FORBIDDEN" and "change_severity" in body["message"]
    assert "sre_oncall" in body["detail"]


def test_viewer_without_headers_cannot_change_anything(client: TestClient, attributed: str) -> None:
    response = client.patch(f"/incidents/{attributed}", json={"severity": "SEV-2", "reason": "x"})
    assert response.status_code == 403


def test_patch_with_wrong_field_type_names_the_field(client: TestClient, attributed: str) -> None:
    response = client.patch(f"/incidents/{attributed}", json={"severity": 5, "reason": "x"}, headers=SRE)
    assert response.status_code == 422
    assert "severity" in response.json()["message"]


def test_patch_send_back_to_review_from_wrong_status_is_409(client: TestClient, attributed: str) -> None:
    response = client.patch(f"/incidents/{attributed}", json={"review_question": "Deliberate?"}, headers=SRE)
    assert response.status_code == 409
    assert response.json()["error"] == "INVALID_TRANSITION"
    assert "ATTRIBUTED" in response.json()["message"]


def test_patch_with_nothing_to_change_is_422(client: TestClient, attributed: str) -> None:
    response = client.patch(f"/incidents/{attributed}", json={}, headers=SRE)
    assert response.status_code == 422


# ---------- POST /incidents/{id}/attribution ----------


def test_confirm_attribution(client: TestClient, attributed: str) -> None:
    response = client.post(
        f"/incidents/{attributed}/attribution",
        json={"decision": "confirm", "note": "matches UO logs"},
        headers=OWNER,
    )
    assert response.status_code == 200
    assert response.json()["attribution"]["id"] == "ATT-0001"


def test_correct_attribution_needs_rationale_and_changes_current_id(
    client: TestClient, attributed: str
) -> None:
    corrected = {
        "id": "ATT-0002",
        "object_name": "ledger-service",
        "changes": [{"field": "http1MaxPendingRequests", "previous": "1024", "current": "10"}],
        "ruled_out": [{"candidate": "notification-config", "reason": "no overflow"}],
    }
    missing = client.post(
        f"/incidents/{attributed}/attribution",
        json={"decision": "correct", "corrected": corrected},
        headers=SRE,
    )
    assert missing.status_code == 422
    ok = client.post(
        f"/incidents/{attributed}/attribution",
        json={"decision": "correct", "corrected": corrected, "rationale": "second field"},
        headers=SRE,
    )
    assert ok.status_code == 200
    assert ok.json()["attribution"]["id"] == "ATT-0002"


def test_decline_from_detected(client: TestClient, svc: IncidentService) -> None:
    incident_id = svc.report_detection(detection())
    response = client.post(
        f"/incidents/{incident_id}/attribution",
        json={"decision": "decline", "reason": "evidence too thin", "missing": ["spans"]},
        headers=SRE,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "NEEDS_REVIEW"


def test_unknown_decision_is_422_naming_the_field(client: TestClient, attributed: str) -> None:
    response = client.post(f"/incidents/{attributed}/attribution", json={"decision": "maybe"}, headers=SRE)
    assert response.status_code == 422
    assert "decision" in response.json()["message"]


def test_manager_cannot_confirm_attribution(client: TestClient, attributed: str) -> None:
    response = client.post(
        f"/incidents/{attributed}/attribution", json={"decision": "confirm"}, headers=MANAGER
    )
    assert response.status_code == 403


# ---------- GET /history/{entity_id} ----------


def test_history_shape_matches_section_6_5(client: TestClient, attributed: str) -> None:
    events = client.get(f"/history/{attributed}").json()
    first = events[0]
    assert set(first) >= {
        "id",
        "stream_id",
        "seq",
        "event_type",
        "at",
        "actor",
        "role",
        "note",
        "before",
        "after",
    }
    assert isinstance(first["id"], int)
    assert (first["event_type"], first["before"], first["after"]) == (
        "incident_detected",
        None,
        {"status": "DETECTED"},
    )
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    assert events[-1]["after"] == {"status": "ATTRIBUTED"}
    assert first["at"].endswith("Z")


def test_history_finds_records_mentioned_in_events(client: TestClient, attributed: str) -> None:
    events = client.get("/history/ATT-0001").json()
    assert [e["event_type"] for e in events] == ["cause_attributed"]


def test_history_of_unknown_id_is_404(client: TestClient) -> None:
    response = client.get("/history/PLAN-9999")
    assert response.status_code == 404
    assert response.json()["error"] == "NOT_FOUND"


# ---------- plans and approvals (R3 S3) ----------


def test_plan_approve_flow_over_http(client: TestClient, attributed: str) -> None:
    body = {
        "mechanism": "pool_limit_lowered",
        "target": "DestinationRule/ledger-service",
        "target_service": "ledger-service",
        "changes": [
            {"field": "trafficPolicy.connectionPool.tcp.maxConnections", "previous": "200", "current": "20"}
        ],
    }
    assert client.post(f"/incidents/{attributed}/plans", json=body, headers=OWNER).status_code == 403
    created = client.post(f"/incidents/{attributed}/plans", json=body, headers=SRE)
    assert created.status_code == 201
    plan = created.json()
    primary = plan["actions"][0]
    assert primary["reversible"] is True and len(primary["verdicts"]) == 9
    assert client.get(f"/incidents/{attributed}/plans").json()[0]["id"] == plan["id"]
    approval = {
        "plan_id": plan["id"],
        "decision": "approved",
        "args_hash": primary["args_hash"],
        "rationale": "ok",
    }
    if plan["status"] == "awaiting_approval":
        wrong = client.post(
            f"/incidents/{attributed}/approvals", json={**approval, "args_hash": "sha256:x"}, headers=SRE
        )
        assert (wrong.status_code, wrong.json()["error"]) == (409, "APPROVAL_MISSING")
        done = client.post(f"/incidents/{attributed}/approvals", json=approval, headers=SRE)
        assert done.status_code == 200 and done.json()["status"] == "approved"
    assert client.get(f"/incidents/{attributed}").json()["status"] == "EXECUTING"


def test_timeout_loop_is_discovered() -> None:
    from chabagan.entrypoints.worker.main import discover

    assert "approval_timeouts" in [loop.name for loop in discover(set())]


def test_execute_action_over_http_202_then_200(client: TestClient, attributed: str) -> None:
    body = {
        "mechanism": "pool_limit_lowered",
        "target": "DestinationRule/ledger-service",
        "target_service": "ledger-service",
        "changes": [
            {"field": "trafficPolicy.connectionPool.tcp.maxConnections", "previous": "200", "current": "20"}
        ],
    }
    plan = client.post(f"/incidents/{attributed}/plans", json=body, headers=SRE).json()
    act = plan["actions"][0]
    client.post(
        f"/incidents/{attributed}/approvals",
        headers=SRE,
        json={"plan_id": plan["id"], "decision": "approved", "args_hash": act["args_hash"]},
    )
    url = f"/incidents/{attributed}/actions"
    missing = client.post(url, json={"action_id": act["id"]}, headers=SRE)
    assert (missing.status_code, missing.json()["error"]) == (422, "VALIDATION_FAILED")
    assert "Idempotency-Key" in missing.json()["message"]
    keyed = {**SRE, "Idempotency-Key": "ui-uuid-1"}
    first = client.post(url, json={"action_id": act["id"]}, headers=keyed)
    again = client.post(url, json={"action_id": act["id"]}, headers=keyed)
    assert (first.status_code, again.status_code) == (202, 200)
    assert again.json() == first.json()
    assert (
        client.post(
            url, json={"action_id": act["id"]}, headers={**MANAGER, "Idempotency-Key": "k"}
        ).status_code
        == 403
    )
    executions = client.get(f"/incidents/{attributed}/executions").json()
    assert [e["status"] for e in executions] == ["queued"]
