"""Outbox, IdempotencyStore and WorldState contracts (in-memory adapters now, PostgreSQL later)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from chabagan.adapters.persistence.memory.idempotency import InMemoryIdempotencyStore
from chabagan.adapters.persistence.memory.outbox import InMemoryOutbox
from chabagan.adapters.persistence.memory.world import InMemoryWorldState
from chabagan.application.ports.idempotency import StoredResponse
from chabagan.domain.shared.errors import IdempotencyKeyReused


class FakeTime:
    def __init__(self) -> None:
        self.now = datetime(2026, 5, 2, 2, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


# ---------- Outbox ----------


def test_outbox_claim_returns_messages_in_order_and_only_once() -> None:
    outbox = InMemoryOutbox()
    outbox.enqueue("remediation", "ACT-1", {"n": 1})
    outbox.enqueue("remediation", "ACT-2", {"n": 2})
    first = outbox.claim("worker-a", limit=1)
    assert [m.key for m in first] == ["ACT-1"]
    assert [m.key for m in outbox.claim("worker-b", limit=10)] == ["ACT-2"]
    assert outbox.claim("worker-c", limit=10) == []


def test_outbox_done_removes_and_fail_retries_later() -> None:
    clock = FakeTime()
    outbox = InMemoryOutbox(now=clock)
    outbox.enqueue("remediation", "ACT-1", {"n": 1})
    [msg] = outbox.claim("worker-a", limit=5)
    outbox.fail(msg.id, "cluster busy", retry_in_seconds=30)
    assert outbox.claim("worker-a", limit=5) == []  # not yet
    clock.now += timedelta(seconds=30)
    [again] = outbox.claim("worker-a", limit=5)
    assert again.id == msg.id and again.attempts == 2 and again.last_error == "cluster busy"
    outbox.done(again.id)
    clock.now += timedelta(hours=1)
    assert outbox.claim("worker-a", limit=5) == []


def test_outbox_payload_is_copied() -> None:
    outbox = InMemoryOutbox()
    payload = {"n": 1}
    outbox.enqueue("t", "k", payload)
    payload["n"] = 2
    assert outbox.claim("w", limit=1)[0].payload == {"n": 1}


# ---------- IdempotencyStore ----------


def test_idempotency_unknown_key_is_none() -> None:
    assert InMemoryIdempotencyStore().get("k-1") is None


def test_idempotency_same_key_same_request_keeps_first_response() -> None:
    store = InMemoryIdempotencyStore()
    first = StoredResponse(status_code=202, body={"execution_id": "EXE-1"}, request_hash="h1")
    store.put("k-1", "execute_action", "h1", first)
    store.put(
        "k-1", "execute_action", "h1", StoredResponse(status_code=202, body={"x": 1}, request_hash="h1")
    )
    assert store.get("k-1") == first


def test_idempotency_same_key_different_request_is_refused() -> None:
    store = InMemoryIdempotencyStore()
    store.put("k-1", "execute_action", "h1", StoredResponse(status_code=202, body={}, request_hash="h1"))
    with pytest.raises(IdempotencyKeyReused):
        store.put("k-1", "execute_action", "h2", StoredResponse(status_code=202, body={}, request_hash="h2"))


def test_idempotency_update_replaces_outcome_for_same_request() -> None:
    store = InMemoryIdempotencyStore()
    store.put(
        "k-1",
        "execute_action",
        "h1",
        StoredResponse(status_code=202, body={"state": "queued"}, request_hash="h1"),
    )
    store.update("k-1", StoredResponse(status_code=200, body={"state": "applied"}, request_hash="h1"))
    assert store.get("k-1").body == {"state": "applied"}


# ---------- WorldState ----------


def test_world_seed_read_and_snapshot() -> None:
    world = InMemoryWorldState()
    world.seed(
        "RUN-1", [("ledger-pool", "maxPendingRequests", "20"), ("ledger-pool", "maxConnections", "100")]
    )
    assert world.read("RUN-1", "ledger-pool", "maxPendingRequests") == "20"
    assert world.read("RUN-1", "ledger-pool", "unknown") is None
    assert world.read("RUN-other", "ledger-pool", "maxPendingRequests") is None
    snap = world.snapshot("RUN-1")
    assert snap == {"ledger-pool": {"maxPendingRequests": "20", "maxConnections": "100"}}
    snap["ledger-pool"]["maxPendingRequests"] = "0"
    assert world.read("RUN-1", "ledger-pool", "maxPendingRequests") == "20"


def test_world_write_changes_one_value() -> None:
    world = InMemoryWorldState()
    world.seed("RUN-1", [("ledger-pool", "maxPendingRequests", "20")])
    world.write("RUN-1", "ledger-pool", "maxPendingRequests", "1024")
    assert world.read("RUN-1", "ledger-pool", "maxPendingRequests") == "1024"
