"""Time helpers for the domain (standard library only).

Durations use the short form found in config/slo.yaml: an integer and one unit
(s, m, h, d), e.g. "5m", "1h", "3d".
"""

from __future__ import annotations

import re
from datetime import timedelta

_DURATION = re.compile(r"^([1-9][0-9]*)([smhd])$")
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(text: str) -> timedelta:
    """Parse "30s" / "5m" / "1h" / "3d" into a positive timedelta. Raises ValueError otherwise."""
    match = _DURATION.match(text) if isinstance(text, str) else None
    if match is None:
        raise ValueError(
            f"invalid duration {text!r}: expected a positive integer and one of s, m, h, d (e.g. '5m')"
        )
    return timedelta(seconds=int(match.group(1)) * _UNIT_SECONDS[match.group(2)])


def format_duration(value: timedelta) -> str:
    """Format a timedelta in the largest whole unit: 1 hour -> "1h", 90 seconds -> "90s"."""
    seconds = int(value.total_seconds())
    if seconds <= 0 or seconds != value.total_seconds():
        raise ValueError(f"duration must be a positive whole number of seconds, got {value!r}")
    for unit in ("d", "h", "m"):
        if seconds % _UNIT_SECONDS[unit] == 0:
            return f"{seconds // _UNIT_SECONDS[unit]}{unit}"
    return f"{seconds}s"
