"""Y3 S1 — the shared analysis fakes behave like the real ports (teammates build against them)."""

from __future__ import annotations

import pytest

from chabagan.application.ports.analysis import IndicatorEvaluator
from tests.fakes.analysis import (
    FakeAnalysisService,
    FakeIndicatorEvaluator,
    make_snapshot,
    recovered_snapshot,
)


def test_default_snapshot_is_corrected_a() -> None:
    s = make_snapshot()
    assert s.single_window_burn["burn"] == pytest.approx(142)
    assert s.fired_tiers == [1, 2, 3, 4] and s.pages and s.decision["severity_hint"] == "SEV-1"
    assert s.budget.consumed == 4260 and s.budget.consumed_pct == pytest.approx(1.64, abs=0.01)


def test_recovered_and_no_data() -> None:
    assert recovered_snapshot().fired_tiers == []
    empty = make_snapshot(error_rate=None)
    assert empty.no_data and empty.sli is None and empty.budget is None


def test_fake_evaluator_scripts_a_sequence() -> None:
    fake: IndicatorEvaluator = FakeIndicatorEvaluator([make_snapshot(), recovered_snapshot()])
    assert fake.evaluate("RUN-0001", "payments-api").pages
    assert not fake.evaluate("RUN-0001", "payments-api").pages
    assert not fake.evaluate("RUN-0001", "payments-api").pages  # last one repeats
    assert len(fake.calls) == 3


def test_fake_analysis_service_records_calls() -> None:
    svc = FakeAnalysisService(attribution="ATT")
    assert svc.attribute("INC-0001") == "ATT" and svc.calls == [("attribute", "INC-0001")]
