"""ET-105 (14D-5): the scenario evidence run has one row per scenario A–H in both readings, checked
against Appendix A. Replays every scenario in-process (~2 min), so it runs with `make test-accept`."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.acceptance

SCRIPT = Path(__file__).resolve().parents[3] / "tools" / "team" / "evidence_scenarios.py"


def _script():
    spec = importlib.util.spec_from_file_location("evidence_scenarios", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_et105_one_row_per_scenario_and_reading_with_the_appendix_a_check() -> None:
    out = _script().run(set())
    keys = {(r["scenario"], r["reading"]) for r in out["rows"]}
    assert {(s, r) for s in "ABCDEFGH" for r in ("part1", "corrected")} <= keys
    assert len(out["rows"]) == len(keys)  # one row each
    for r in out["rows"]:
        assert {"detected", "severity", "cause", "decision", "outcome", "matches"} <= r.keys()
        assert r["detected"]
        assert r["matches"] is not None  # every A-H run has a label
        assert r["matches"] == (not r["mismatches"])
    assert out["commit"] and out["seeds"] and out["summary"]["rows"] == len(out["rows"])
