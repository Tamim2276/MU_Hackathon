"""Incident statuses and the allowed moves between them (plan section 4.14)."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType


class IncidentStatus(StrEnum):
    DETECTED = "DETECTED"
    ATTRIBUTING = "ATTRIBUTING"
    ATTRIBUTED = "ATTRIBUTED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


_S = IncidentStatus

ALLOWED_TRANSITIONS: Mapping[IncidentStatus, frozenset[IncidentStatus]] = MappingProxyType(
    {
        _S.DETECTED: frozenset({_S.ATTRIBUTING}),
        _S.ATTRIBUTING: frozenset({_S.ATTRIBUTED, _S.NEEDS_REVIEW}),
        _S.NEEDS_REVIEW: frozenset({_S.ATTRIBUTING}),
        _S.ATTRIBUTED: frozenset({_S.PLANNING}),
        _S.PLANNING: frozenset({_S.AWAITING_APPROVAL, _S.EXECUTING, _S.ESCALATED}),
        _S.AWAITING_APPROVAL: frozenset({_S.EXECUTING, _S.NEEDS_REVIEW, _S.ESCALATED}),
        _S.EXECUTING: frozenset({_S.VERIFYING, _S.ESCALATED}),
        _S.VERIFYING: frozenset({_S.RESOLVED, _S.PLANNING, _S.ESCALATED}),
        _S.ESCALATED: frozenset({_S.PLANNING}),
        _S.RESOLVED: frozenset({_S.ATTRIBUTING}),
    }
)


def can_move(current: IncidentStatus, target: IncidentStatus) -> bool:
    return target in ALLOWED_TRANSITIONS[current]
