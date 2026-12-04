"""Y1 — time helpers in domain/shared/time.py (S1: durations; S2 adds ISO/BST, ET-14)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from chabagan.domain.shared.time import (
    BST,
    format_display,
    format_duration,
    parse_duration,
    parse_instant,
    parse_offset,
    to_display,
    to_utc,
)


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


# --- S2: instants, UTC storage, BST display (ET-14) ---------------------------


def test_offset_timestamp_is_the_same_instant_in_utc() -> None:  # ET-14
    bst = parse_instant("2026-12-03T02:01:00+06:00")
    utc = parse_instant("2026-12-02T20:01:00+00:00")
    assert bst == utc
    assert bst.tzinfo == UTC  # stored normalised to UTC
    assert bst == datetime(2026, 12, 2, 20, 1, tzinfo=UTC)


def test_z_suffix_is_accepted() -> None:
    assert parse_instant("2026-12-02T20:01:00Z") == datetime(2026, 12, 2, 20, 1, tzinfo=UTC)


def test_utc_instant_is_shown_in_bst() -> None:  # ET-14
    instant = parse_instant("2026-12-02T20:01:00Z")
    assert format_display(instant) == "02:01:00 BST"
    assert format_display(instant, with_date=True) == "2026-12-03 02:01:00 BST"
    assert to_display(instant).utcoffset() == timedelta(hours=6)


@pytest.mark.parametrize("bad", ["2026-12-03T02:01:00", "2026-12-03", "not a time", ""])
def test_timestamp_without_offset_is_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_instant(bad)


def test_naive_datetime_is_never_guessed() -> None:
    with pytest.raises(ValueError, match="offset"):
        to_utc(datetime(2026, 12, 3, 2, 1))


def test_window_offset_plus_seconds_gives_absolute_time() -> None:
    start = parse_instant("2026-12-03T02:00:00+06:00")
    assert format_display(start + timedelta(seconds=299)) == "02:04:59 BST"


@pytest.mark.parametrize(("text", "hours"), [("+06:00", 6), ("+00:00", 0), ("-05:30", -5.5)])
def test_parse_offset(text: str, hours: float) -> None:
    assert parse_offset(text).utcoffset(None) == timedelta(hours=hours)


def test_display_offset_comes_from_config_value() -> None:
    instant = parse_instant("2026-12-02T20:01:00Z")
    assert format_display(instant, offset=parse_offset("+00:00")) == "20:01:00 UTC+00:00"
    assert BST.utcoffset(None) == timedelta(hours=6)


@pytest.mark.parametrize("bad", ["6", "+6", "+06:60", "UTC", "+25:00"])
def test_parse_offset_rejects_bad_input(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_offset(bad)
