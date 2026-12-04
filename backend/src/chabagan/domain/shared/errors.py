"""Domain errors carrying the statement §12 error codes (plan section 6.3).

The domain only knows the code and a readable message; the HTTP status for each code
is mapped in the API layer (entrypoints/api/errors.py).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar


class ErrorCode(StrEnum):
    VALIDATION_FAILED = "VALIDATION_FAILED"
    NOT_FOUND = "NOT_FOUND"
    FORBIDDEN = "FORBIDDEN"
    APPROVAL_MISSING = "APPROVAL_MISSING"
    INVALID_TRANSITION = "INVALID_TRANSITION"
    RECENT_HUMAN_CHANGE = "RECENT_HUMAN_CHANGE"
    REFUSED_BY_GUARD = "REFUSED_BY_GUARD"
    VERIFICATION_MISSING = "VERIFICATION_MISSING"
    IDEMPOTENCY_KEY_REUSED = "IDEMPOTENCY_KEY_REUSED"
    READ_ONLY_MODE = "READ_ONLY_MODE"
    AI_UNAVAILABLE = "AI_UNAVAILABLE"
    TELEMETRY_UNAVAILABLE = "TELEMETRY_UNAVAILABLE"


class DomainError(Exception):
    """Base class. Body shape: {"error": code, "message": ..., "detail": what the caller can do}."""

    code: ClassVar[ErrorCode]

    def __init__(self, message: str, detail: str = "", **context: Any) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail
        self.context: dict[str, Any] = context

    def body(self) -> dict[str, str]:
        return {"error": self.code.value, "message": self.message, "detail": self.detail}


class ValidationFailed(DomainError):
    code = ErrorCode.VALIDATION_FAILED

    def __init__(self, field: str, problem: str) -> None:
        super().__init__(
            f"Field '{field}' is invalid: {problem}",
            f"Correct the field '{field}' and send the request again.",
            field=field,
        )


class NotFound(DomainError):
    code = ErrorCode.NOT_FOUND

    def __init__(self, kind: str, record_id: str) -> None:
        super().__init__(
            f"No {kind} with id '{record_id}'.",
            "Check the id; similar ids are never substituted.",
            kind=kind,
            record_id=record_id,
        )


class Forbidden(DomainError):
    code = ErrorCode.FORBIDDEN

    def __init__(self, permission: str, roles_holding_it: Iterable[str]) -> None:
        roles = sorted(roles_holding_it)
        super().__init__(
            f"Your role lacks the permission '{permission}'.",
            f"Ask someone with one of these roles: {', '.join(roles)}.",
            permission=permission,
            roles=roles,
        )


class ApprovalMissing(DomainError):
    code = ErrorCode.APPROVAL_MISSING

    def __init__(self, action_id: str, *, approver_role: str, current_status: str) -> None:
        super().__init__(
            f"Action '{action_id}' has no approval for this exact action.",
            f"Ask a user with role '{approver_role}' to approve it; the incident stays in {current_status}.",
            action_id=action_id,
            approver_role=approver_role,
            current_status=current_status,
        )


class InvalidTransition(DomainError):
    code = ErrorCode.INVALID_TRANSITION

    def __init__(self, *, current: str, attempted: str) -> None:
        super().__init__(
            f"Cannot move from {current} to {attempted}; the incident is {current}.",
            f"Only the moves allowed from {current} are possible.",
            current=current,
            attempted=attempted,
        )


class RecentHumanChange(DomainError):
    code = ErrorCode.RECENT_HUMAN_CHANGE

    def __init__(self, *, principal: str, changed_at: datetime, current_status: str) -> None:
        super().__init__(
            f"The target was changed by {principal} at {changed_at.isoformat()}, too recently to act alone.",
            f"The incident stays in {current_status}. Request a human review to continue.",
            principal=principal,
            changed_at=changed_at,
            current_status=current_status,
        )


class RefusedByGuard(DomainError):
    code = ErrorCode.REFUSED_BY_GUARD

    def __init__(self, guard: str, reason: str) -> None:
        super().__init__(
            f"Guard '{guard}' refused the action: {reason}",
            "Choose another action or escalate to a human.",
            guard=guard,
            reason=reason,
        )


class VerificationMissing(DomainError):
    code = ErrorCode.VERIFICATION_MISSING

    def __init__(self, incident_id: str) -> None:
        super().__init__(
            f"Incident '{incident_id}' has no recorded recovery verification.",
            "Wait for verification to record a recovery before closing.",
            incident_id=incident_id,
        )


class IdempotencyKeyReused(DomainError):
    code = ErrorCode.IDEMPOTENCY_KEY_REUSED

    def __init__(self, key: str) -> None:
        super().__init__(
            f"Idempotency key '{key}' was already used for a different request.",
            "Use a new key for a new request, or resend the original request unchanged.",
            key=key,
        )


class ReadOnlyMode(DomainError):
    code = ErrorCode.READ_ONLY_MODE

    def __init__(self) -> None:
        super().__init__(
            "The audit trail is unreachable, so no changes are accepted.",
            "Reads still work. Retry the change when the audit trail is back.",
        )


class AiUnavailable(DomainError):
    code = ErrorCode.AI_UNAVAILABLE

    def __init__(self) -> None:
        super().__init__(
            "No reasoning service is available.",
            "Your input is preserved; manual review is available.",
        )


class TelemetryUnavailable(DomainError):
    code = ErrorCode.TELEMETRY_UNAVAILABLE

    def __init__(self) -> None:
        super().__init__(
            "Telemetry is unavailable on both the live and the backup path.",
            "Retry later; no decision is made without telemetry.",
        )
