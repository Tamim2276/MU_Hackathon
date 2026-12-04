"""Y1 — time helpers in domain/shared/time.py (S1: durations; S2 adds ISO/BST, ET-14)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from chabagan.domain.shared.time import format_duration, parse_duration


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("30s", timedelta(seconds=30)),
        ("5m", timedelta(minutes=5)),
        ("30m", timedelta(minutes=30)),
        ("1h", timedelta(hours=1)),
        ("2h", timedelta(hours=2)),
        ("6h", timedelta(hours=6)),
        ("1d", timedelta(days=1)),
        ("3d", timedelta(days=3)),
    ],
)
def test_parse_duration(text: str, expected: timedelta) -> None:
    assert parse_duration(text) == expected
    assert format_duration(expected) == text


@pytest.mark.parametrize("bad", ["", "5", "1w", "-5m", "0m", "5 m", "m5", "1.5h"])
def test_parse_duration_rejects_bad_input(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_duration(bad)
