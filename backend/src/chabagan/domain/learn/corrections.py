"""Operator corrections that later decisions reuse (R14, plan 4.15 "Corrections reuse").

An operator correction stores a pattern and what it means, e.g. a change message containing
"during freeze" is a `deliberate` change. Later intent judgements check the active corrections first and
cite the one that decided (`influenced_by: [COR-...]`), so a person can see why the answer changed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from chabagan.domain.shared.errors import ValidationFailed

INTENTS = ("deliberate", "mistake", "unclear")
TARGET_KINDS = ("intent",)
MAX_PATTERN = 200


@dataclass(frozen=True)
class Correction:
    id: str
    incident_id: str
    target_kind: str  # TARGET_KINDS: what the correction changes in later decisions
    pattern: str  # case-insensitive regular expression over the change message
    intent: str  # INTENTS
    actor: str
    role: str
    rationale: str
    created_at: datetime
    active: bool = True
    before: str | None = None  # what the platform had said on the corrected incident, if known

    def matches(self, message: str) -> bool:
        return self.active and re.search(self.pattern, message or "", re.I) is not None


def validate(pattern: str, intent: str, rationale: str, target_kind: str = "intent") -> None:
    if target_kind not in TARGET_KINDS:
        raise ValidationFailed("target_kind", f"use one of {', '.join(TARGET_KINDS)}")
    if intent not in INTENTS:
        raise ValidationFailed("intent", f"use one of {', '.join(INTENTS)}")
    if not pattern.strip() or len(pattern) > MAX_PATTERN:
        raise ValidationFailed("pattern", f"a pattern of 1..{MAX_PATTERN} characters is required")
    try:
        re.compile(pattern)
    except re.error as err:
        raise ValidationFailed("pattern", f"not a valid regular expression: {err}") from None
    if not rationale.strip():
        raise ValidationFailed("rationale", "a correction needs a rationale")


def first_match(corrections: Iterable[Correction], message: str) -> Correction | None:
    """The oldest active correction whose pattern matches: the first operator decision wins, stably."""
    found = [c for c in corrections if c.matches(message)]
    return min(found, key=lambda c: (c.created_at, c.id)) if found else None
