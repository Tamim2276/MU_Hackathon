"""Identifier helpers (standard library only).

Request observation ids are derived, not stored (Appendix A.2): "REQ-" followed by the
row's one-based position, zero-padded to five digits. Malformed ids are rejected and
never mapped to a nearby valid one (statement section 8).
"""

from __future__ import annotations

import re

_REQUEST_ID = re.compile(r"^REQ-([0-9]{5,})$")
_PREFIX = re.compile(r"^[A-Z]{2,5}$")


def request_id(seq: int) -> str:
    """REQ-00001 for seq 1. Sequences past 99,999 keep all their digits."""
    if seq < 1:
        raise ValueError(f"request sequence must be >= 1, got {seq}")
    return f"REQ-{seq:05d}"


def parse_request_id(text: str) -> int:
    """Return the one-based sequence of a REQ- id; raise ValueError for anything malformed."""
    match = _REQUEST_ID.match(text) if isinstance(text, str) else None
    if match is None or int(match.group(1)) < 1:
        raise ValueError(f"not a request observation id: {text!r} (expected REQ-00001 style)")
    return int(match.group(1))


def prefixed_id(prefix: str, number: int, width: int = 4) -> str:
    """Record ids such as RUN-0001, INC-0007, ATT-0003 (prefix: 2-5 upper-case letters)."""
    if not _PREFIX.match(prefix):
        raise ValueError(f"invalid id prefix {prefix!r}: use 2-5 upper-case letters")
    if number < 1:
        raise ValueError(f"id number must be >= 1, got {number}")
    return f"{prefix}-{number:0{width}d}"
