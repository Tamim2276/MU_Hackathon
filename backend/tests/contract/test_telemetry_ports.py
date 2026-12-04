"""Telemetry port contracts (Y9 S2): every adapter answers the same questions the same way.

Parametrised over the adapters that exist now (memory, SQL on SQLite). Ariful's live adapters
(Prometheus / Loki / Tempo, A9) join by adding a name to ADAPTERS and a factory to `_make`.
Also ET-82: OTLP keys are normalised by the anti-corruption layer before they reach any port.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from chabagan.adapters.clock.clocks import FixedClock
from chabagan.adapters.persistence.memory.telemetry import InMemoryTelemetryStore
from chabagan.adapters.persistence.sqlalchemy.base import create_all
from chabagan.adapters.persistence.sqlalchemy.repo_telemetry import SqlTelemetryStore
from chabagan.adapters.telemetry.fixture import otlp
from chabagan.adapters.telemetry.fixture.catalogue import FixtureCatalogue
from chabagan.application.usecases.analysis.replay import ReplayScenario, StartRun

REPO = Path(__file__).resolve().parents[3]
CAT = FixtureCatalogue(REPO / "fixtures")
ADAPTERS = ["memory", "sql"]
EVER = datetime(1970, 1, 1, tzinfo=UTC)


def _make(name: str):
    if name == "memory":
        return InMemoryTelemetryStore()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    create_all(engine)
    return SqlTelemetryStore(engine)


@pytest.fixture(params=ADAPTERS)
def loaded(request: pytest.FixtureRequest) -> Iterator[tuple[object, str, str]]:
    """A store with Part I scenario A and advanced scenario I loaded (both shapes of data)."""
    store = _make(request.param)
    replay = ReplayScenario(CAT, store, store, FixedClock(datetime(2026, 12, 4, tzinfo=UTC)))
    a = replay.start(StartRun("A", "corrected")).id
    i = replay.start(StartRun("I", next(e.reading for e in CAT.entries() if e.scenario == "I"))).id
    yield store, a, i


def _window(store, run_id: str) -> tuple[datetime, datetime]:
    run = store.get(run_id)
    return run.window_start, run.window_end


# ---- MetricsQuery --------------------------------------------------------------------------------------


def test_requests_are_inclusive_ordered_and_carry_their_query(loaded) -> None:
    store, a, _ = loaded
    start, end = _window(store, a)
    res = store.requests(a, start, start + timedelta(seconds=1))
    assert res.items and all(start <= r.ts <= start + timedelta(seconds=1) for r in res.items)
    assert [r.ts for r in res.items] == sorted(r.ts for r in res.items)
    assert res.query and res.backend


def test_window_metrics_filter_labels_exactly(loaded) -> None:
    store, a, _ = loaded
    every = store.window_metrics(a).items
    name, labels = every[0].name, dict(every[0].labels)
    got = store.window_metrics(a, name, labels).items
    assert got and all(m.name == name and all(m.labels.get(k) == v for k, v in labels.items()) for m in got)
    assert store.window_metrics(a, name, {**labels, "service": "no-such-service"}).items == []


def test_counters_keep_nulls_and_resets_and_name_the_gaps(loaded) -> None:
    store, _, i = loaded
    res = store.counters(i, "istio_requests_total")
    assert res.items and res.query
    assert any(v is None for s in res.items for v in s.values)  # scrape gap kept as null, not zero
    assert res.gaps and "missing point" in res.gaps[0]
    pods = store.counters(
        i, "istio_requests_total", {"pod": next(s.labels["pod"] for s in res.items if "pod" in s.labels)}
    )
    vals = [v for v in pods.items[0].values if v is not None]
    assert any(b < a for a, b in zip(vals, vals[1:], strict=False))  # the reset is stored as written


# ---- LogQuery / TraceQuery -------------------------------------------------------------------------------


def test_logs_filter_and_show_the_query(loaded) -> None:
    store, _, i = loaded
    start, end = _window(store, i)
    every = store.logs(i, start, end).items
    assert every
    tid = next(x.trace_id for x in every if x.trace_id)
    res = store.logs(i, start, end, trace_id=tid)
    assert res.items and all(x.trace_id == tid for x in res.items) and tid in res.query
    assert store.logs(i, start, end, contains="no-such-text").items == []


def test_spans_filter_by_trace_and_name_an_empty_result_as_a_gap(loaded) -> None:
    store, _, i = loaded
    start, end = _window(store, i)
    every = store.spans(i, start, end).items
    tid = every[0].trace_id
    res = store.spans(i, start, end, trace_id=tid)
    assert res.items and all(s.trace_id == tid for s in res.items) and tid in res.query
    empty = store.spans(i, start, end, trace_id="0" * 32)
    assert empty.items == [] and empty.gaps


# ---- ChangeEventQuery ------------------------------------------------------------------------------------


def test_changes_cover_four_sources_and_filter_by_source(loaded) -> None:
    store, _, i = loaded
    assert set(store.sources()) >= {"git", "gitops", "k8s_audit", "feature_flag"}
    every = store.changes(i, EVER, datetime(2100, 1, 1, tzinfo=UTC)).items
    assert {c.source for c in every} == {"git", "gitops", "k8s_audit", "feature_flag"}
    assert [c.at for c in every] == sorted(c.at for c in every)
    git = store.changes(i, EVER, datetime(2100, 1, 1, tzinfo=UTC), sources=frozenset({"git"}))
    assert git.items and {c.source for c in git.items} == {"git"} and "git" in git.query


# ---- ET-82: the anti-corruption layer normalises OTLP keys before any port sees them ----------------------


def test_et82_otlp_keys_are_normalised() -> None:
    attrs = otlp.attributes(
        [
            {"key": "Service_Name", "value": {"stringValue": "payments-api"}},
            {"key": "http.status_code", "value": {"intValue": "503"}},
        ]
    )
    assert attrs.get("service.name") == "payments-api" and "Service_Name" not in attrs
    assert str(attrs.get("http.response.status_code")) == "503" and "http.status_code" not in attrs
