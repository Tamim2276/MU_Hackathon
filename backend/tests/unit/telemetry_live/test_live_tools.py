"""A9 — replay_live tags every resource with run.id; fixture_exporter keeps gaps and advances points."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

TOOLS = Path(__file__).resolve().parents[4] / "tools" / "team"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_replay_live_adds_run_id_without_touching_the_input() -> None:
    tool = _load("replay_live")
    payload = {
        "resourceSpans": [
            {"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "a"}}]}}
        ]
    }
    tagged = tool.tag(payload, "resourceSpans", "RUN-0007")
    attrs = tagged["resourceSpans"][0]["resource"]["attributes"]
    assert {"key": "run.id", "value": {"stringValue": "RUN-0007"}} in attrs
    assert len(payload["resourceSpans"][0]["resource"]["attributes"]) == 1  # original unchanged
    assert tool.shift({"startTimeUnixNano": "100", "x": [{"endTimeUnixNano": "5"}]}, 10) == {
        "startTimeUnixNano": "110",
        "x": [{"endTimeUnixNano": "15"}],
    }


def test_exporter_renders_run_id_and_leaves_scrape_gaps_out() -> None:
    tool = _load("fixture_exporter")
    counters = [
        {"name": "istio_requests_total", "labels": {"response_code": "503"}, "values": [1, None, 3]},
        {"name": "up", "labels": {}, "type": "gauge", "values": [1, 1, 0]},
    ]
    text = tool.render(counters, 1, "RUN-0007")
    assert "# TYPE istio_requests_total counter" in text
    assert (
        "istio_requests_total{" not in text.split("# TYPE up")[0].split("counter\n", 1)[1]
    )  # gap → no sample
    assert 'up{run_id="RUN-0007"} 1' in text
    assert 'istio_requests_total{response_code="503",run_id="RUN-0007"} 3' in tool.render(
        counters, 2, "RUN-0007"
    )


def test_exporter_position_advances_then_holds() -> None:
    tool = _load("fixture_exporter")
    assert tool.position(0.0, 0.0, 10, 20, 15.0) == 10
    assert tool.position(0.0, 46.0, 10, 20, 15.0) == 13
    assert tool.position(0.0, 10_000.0, 10, 20, 15.0) == 20
