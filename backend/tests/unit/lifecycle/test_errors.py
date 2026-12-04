"""Domain errors carry the §12 error codes and enough context for a useful message."""

from datetime import UTC, datetime

import pytest

from chabagan.domain.shared.errors import (
    AiUnavailable,
    ApprovalMissing,
    DomainError,
    ErrorCode,
    Forbidden,
    IdempotencyKeyReused,
    InvalidTransition,
    NotFound,
    ReadOnlyMode,
    RecentHumanChange,
    RefusedByGuard,
    TelemetryUnavailable,
    ValidationFailed,
    VerificationMissing,
)

# The exact codes from statement §12 / plan section 6.3.
SECTION_12_CODES = {
    "VALIDATION_FAILED",
    "NOT_FOUND",
    "FORBIDDEN",
    "APPROVAL_MISSING",
    "INVALID_TRANSITION",
    "RECENT_HUMAN_CHANGE",
    "REFUSED_BY_GUARD",
    "VERIFICATION_MISSING",
    "IDEMPOTENCY_KEY_REUSED",
    "READ_ONLY_MODE",
    "AI_UNAVAILABLE",
    "TELEMETRY_UNAVAILABLE",
}


def test_error_codes_match_section_12_exactly() -> None:
    assert {c.value for c in ErrorCode} == SECTION_12_CODES


def test_every_code_has_exactly_one_error_class() -> None:
    classes = DomainError.__subclasses__()
    assert sorted(c.code.value for c in classes) == sorted(SECTION_12_CODES)


def test_body_has_error_message_and_detail() -> None:
    err = NotFound("incident", "INC-x")
    assert err.body() == {"error": "NOT_FOUND", "message": err.message, "detail": err.detail}
    assert "incident" in err.message and "INC-x" in err.message


def test_validation_failed_names_the_field() -> None:
    err = ValidationFailed("reason", "a reason is required to change severity")
    assert err.code is ErrorCode.VALIDATION_FAILED
    assert err.context["field"] == "reason"
    assert "reason" in err.message


def test_forbidden_names_permission_and_roles_holding_it() -> None:
    err = Forbidden("approve_action", ["approver", "admin"])
    assert "approve_action" in err.message
    assert "approver" in err.detail and "admin" in err.detail


def test_approval_missing_names_approver_role_and_kept_state() -> None:
    err = ApprovalMissing("ACT-1", approver_role="approver", current_status="AWAITING_APPROVAL")
    assert "approver" in err.detail
    assert err.context["current_status"] == "AWAITING_APPROVAL"


def test_invalid_transition_names_current_status() -> None:
    err = InvalidTransition(current="DETECTED", attempted="RESOLVED")
    assert "DETECTED" in err.message
    assert err.context == {"current": "DETECTED", "attempted": "RESOLVED"}


def test_recent_human_change_names_the_human_time_and_offers_review() -> None:
    at = datetime(2026, 5, 2, 2, 1, tzinfo=UTC)
    err = RecentHumanChange(principal="someone", changed_at=at, current_status="AWAITING_APPROVAL")
    assert "someone" in err.message
    assert at.isoformat() in err.message
    assert "review" in err.detail.lower()


def test_refused_by_guard_names_guard_and_reason() -> None:
    err = RefusedByGuard("value_sanity", "rolling back to 0 would block every request")
    assert "value_sanity" in err.message and "block every request" in err.message


def test_remaining_errors_have_their_codes() -> None:
    assert VerificationMissing("INC-x").code is ErrorCode.VERIFICATION_MISSING
    assert IdempotencyKeyReused("k-1").code is ErrorCode.IDEMPOTENCY_KEY_REUSED
    assert ReadOnlyMode().code is ErrorCode.READ_ONLY_MODE
    assert AiUnavailable().code is ErrorCode.AI_UNAVAILABLE
    assert TelemetryUnavailable().code is ErrorCode.TELEMETRY_UNAVAILABLE


def test_ai_unavailable_says_input_is_kept_and_offers_manual_review() -> None:
    detail = AiUnavailable().detail.lower()
    assert "preserved" in detail and "manual review" in detail


def test_domain_errors_are_exceptions() -> None:
    with pytest.raises(DomainError) as info:
        raise InvalidTransition(current="RESOLVED", attempted="EXECUTING")
    assert str(info.value) == info.value.message
