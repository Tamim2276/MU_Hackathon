"""EventStore contract. Every adapter (in-memory now, PostgreSQL in R2 S2) must pass these tests."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from chabagan.adapters.persistence.memory.events import InMemoryEventStore
from chabagan.application.ports.events import ConcurrencyConflict, EventStore, StoreUnavailable
from chabagan.domain.shared.events import DomainEvent, EventType

T0 = datetime(2026, 5, 2, 2, 0, tzinfo=UTC)

FACTORIES: dict[str, Callable[[], EventStore]] = {"memory": InMemoryEventStore}


@pytest.fixture(params=list(FACTORIES), ids=list(FACTORIES))
def store(request: pytest.FixtureRequest) -> EventStore:
    return FACTORIES[request.param]()


def ev(record_id: str, n: int = 0, **payload: str) -> DomainEvent:
    return DomainEvent(
        event_type=EventType.INDICATOR_COMPUTED,
        at=T0 + timedelta(seconds=n),
        actor="detector",
        role="system",
        record_id=record_id,
        payload=payload,
    )


def test_append_returns_new_version_and_load_keeps_order(store: EventStore) -> None:
    assert store.append("INC-1", [ev("INC-1", 0), ev("INC-1", 1)], expected_version=0) == 2
    assert store.append("INC-1", [ev("INC-1", 2)], expected_version=2) == 3
    loaded = store.load("INC-1")
    assert [e.seq for e in loaded] == [1, 2, 3]
    assert [e.at for e in loaded] == [T0, T0 + timedelta(seconds=1), T0 + timedelta(seconds=2)]
    assert all(e.stream_id == "INC-1" for e in loaded)
    assert len({e.id for e in loaded}) == 3


def test_unknown_stream_loads_empty(store: EventStore) -> None:
    assert store.load("INC-none") == []


def test_wrong_expected_version_is_a_conflict_and_writes_nothing(store: EventStore) -> None:
    store.append("INC-1", [ev("INC-1")], expected_version=0)
    with pytest.raises(ConcurrencyConflict):
        store.append("INC-1", [ev("INC-1", 1)], expected_version=0)
    assert len(store.load("INC-1")) == 1


def test_expected_version_none_skips_the_check(store: EventStore) -> None:
    store.append("INC-1", [ev("INC-1")], expected_version=None)
    assert store.append("INC-1", [ev("INC-1", 1)], expected_version=None) == 2


def test_streams_are_separate(store: EventStore) -> None:
    store.append("INC-1", [ev("INC-1")], expected_version=0)
    store.append("INC-2", [ev("INC-2")], expected_version=0)
    assert [e.record_id for e in store.load("INC-2")] == ["INC-2"]


def test_history_finds_events_by_record_id_or_by_an_id_in_the_payload(store: EventStore) -> None:
    store.append("INC-1", [ev("INC-1", 0), ev("INC-1", 1, plan_id="PLN-7")], expected_version=0)
    store.append("INC-2", [ev("INC-2", 2, action_id="ACT-3")], expected_version=0)
    assert len(store.history("INC-1")) == 2
    assert [e.seq for e in store.history("PLN-7")] == [2]
    assert [e.stream_id for e in store.history("ACT-3")] == ["INC-2"]
    assert store.history("PLN-unknown") == []


def test_probe_reports_availability(store: EventStore) -> None:
    store.probe()  # healthy: no error


def test_memory_store_can_simulate_an_outage() -> None:
    store = InMemoryEventStore()
    store.available = False
    with pytest.raises(StoreUnavailable):
        store.probe()
    with pytest.raises(StoreUnavailable):
        store.append("INC-1", [ev("INC-1")], expected_version=0)
