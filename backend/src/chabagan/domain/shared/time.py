"""Time helpers for the domain (standard library only).

Rules (statement section 3): timestamps carry an explicit UTC offset, are stored
normalised to UTC and are shown in Bangladesh Standard Time (UTC+6). A timestamp
without an offset is ambiguous and is rejected, never guessed.

Durations use the short form found in config/slo.yaml: an integer and one unit
(s, m, h, d), e.g. "5m", "1h", "3d".
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone

BST = timezone(timedelta(hours=6), "BST")
_OFFSET = re.compile(r"^([+-])([01][0-9]|2[0-3]):([0-5][0-9])$")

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


def to_utc(value: datetime) -> datetime:
    """Normalise an offset-aware datetime to UTC. A naive datetime raises ValueError."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"timestamp {value.isoformat()} has no UTC offset; refusing to guess one")
    return value.astimezone(UTC)


def parse_instant(text: str) -> datetime:
    """Parse ISO 8601 with an explicit offset ("...+06:00" or "...Z") into a UTC datetime."""
    try:
        value = datetime.fromisoformat(text)
    except (TypeError, ValueError) as error:
        raise ValueError(f"invalid ISO 8601 timestamp {text!r}") from error
    return to_utc(value)


def parse_offset(text: str) -> timezone:
    """Parse a display offset such as "+06:00" (from config) into a fixed timezone."""
    match = _OFFSET.match(text) if isinstance(text, str) else None
    if match is None:
        raise ValueError(f"invalid UTC offset {text!r}: expected +HH:MM or -HH:MM")
    sign = -1 if match.group(1) == "-" else 1
    delta = timedelta(hours=int(match.group(2)), minutes=int(match.group(3)))
    return BST if sign * delta == timedelta(hours=6) else timezone(sign * delta)


def _label(offset: timezone) -> str:
    delta = offset.utcoffset(None)
    if delta == timedelta(hours=6):
        return "BST"
    sign = "-" if delta < timedelta(0) else "+"
    minutes = abs(int(delta.total_seconds())) // 60
    return f"UTC{sign}{minutes // 60:02d}:{minutes % 60:02d}"


def to_display(value: datetime, offset: timezone = BST) -> datetime:
    """Convert a stored UTC instant to the display offset (BST by default)."""
    return to_utc(value).astimezone(offset)


def format_display(value: datetime, offset: timezone = BST, *, with_date: bool = False) -> str:
    """Operator-facing time, e.g. "02:01:00 BST" or "2026-12-03 02:01:00 BST"."""
    local = to_display(value, offset)
    pattern = "%Y-%m-%d %H:%M:%S" if with_date else "%H:%M:%S"
    return f"{local.strftime(pattern)} {_label(offset)}"
