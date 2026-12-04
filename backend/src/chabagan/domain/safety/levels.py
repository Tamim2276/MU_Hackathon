"""Recovery ladder, idempotency classes and autonomy levels (plan 4.5, 4.11)."""

from __future__ import annotations

from enum import StrEnum
from functools import total_ordering


@total_ordering
class _Ordered(StrEnum):
    """String enum whose members compare by their position in the class."""

    def _rank(self) -> int:
        return list(type(self)).index(self)

    def __lt__(self, other: object) -> bool:
        if type(other) is not type(self):
            return NotImplemented
        return self._rank() < other._rank()  # type: ignore[attr-defined]

    def __hash__(self) -> int:
        return hash(self.value)


class LadderLevel(_Ordered):
    """Least to most invasive."""

    RETRY_WITH_BACKOFF = "retry_with_backoff"
    REFRESH = "refresh"
    CIRCUIT_BREAK = "circuit_break"
    FALL_BACK = "fall_back"
    ROLL_BACK = "roll_back"
    QUARANTINE = "quarantine"
    ESCALATE = "escalate"


class AutonomyLevel(_Ordered):
    L0 = "L0"  # observe and explain
    L1 = "L1"  # propose; a human confirms each step
    L2 = "L2"  # execute after a named human approves the exact action and arguments
    L3 = "L3"  # execute idempotent, reversible, allowlisted actions, then report


class IdempotencyClass(StrEnum):
    IDEMPOTENT = "idempotent"
    NON_IDEMPOTENT = "non_idempotent"
    IRREVERSIBLE = "irreversible"
