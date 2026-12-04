"""Y1 S2 — identifiers in domain/shared/ids.py (Appendix A.2: REQ- ids are derived, never stored)."""

from __future__ import annotations

import pytest

from chabagan.domain.shared.ids import parse_request_id, prefixed_id, request_id


@pytest.mark.parametrize(("seq", "text"), [(1, "REQ-00001"), (42, "REQ-00042"), (32400, "REQ-32400")])
def test_request_id_round_trip(seq: int, text: str) -> None:
    assert request_id(seq) == text
    assert parse_request_id(text) == seq


def test_request_id_wider_than_five_digits_is_not_truncated() -> None:
    assert request_id(123456) == "REQ-123456"
    assert parse_request_id("REQ-123456") == 123456


@pytest.mark.parametrize("bad", [0, -1])
def test_request_id_needs_a_positive_sequence(bad: int) -> None:
    with pytest.raises(ValueError):
        request_id(bad)


@pytest.mark.parametrize("bad", ["REQ-1", "REQ-0000A", "req-00001", "MET-00001", "REQ-00000", ""])
def test_malformed_request_id_is_rejected_not_guessed(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_request_id(bad)


def test_prefixed_ids() -> None:
    assert prefixed_id("RUN", 1) == "RUN-0001"
    assert prefixed_id("INC", 12345) == "INC-12345"
    with pytest.raises(ValueError):
        prefixed_id("run", 1)
    with pytest.raises(ValueError):
        prefixed_id("RUN", 0)
