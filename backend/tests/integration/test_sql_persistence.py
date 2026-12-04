"""PostgreSQL outbox, idempotency keys, unit of work, incident projection, ids and seed (R2 S2)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from chabagan.adapters.persistence.sqlalchemy.models.incidents import (
    DemoUserRow,
    IncidentRow,
    SystemSettingRow,
)
from chabagan.adapters.persistence.sqlalchemy.repo_events import SqlEventStore
from chabagan.adapters.persistence.sqlalchemy.repo_idempotency import SqlIdempotencyStore
from chabagan.adapters.persistence.sqlalchemy.repo_incidents import IncidentProjection, SqlIdAllocator
from chabagan.adapters.persistence.sqlalchemy.repo_outbox import SqlOutbox
from chabagan.adapters.persistence.sqlalchemy.repo_reference import seed_reference_data
from chabagan.adapters.persistence.sqlalchemy.uow import SqlUnitOfWork
from chabagan.application.ports.idempotency import StoredResponse
from chabagan.domain.lifecycle import Incident, Stamp
from chabagan.domain.shared.errors import IdempotencyKeyReused
from tests.integration.sql_db import clean_session, db_engine

pytestmark = pytest.mark.integration

T0 = datetime(2026, 5, 2, 2, 0, tzinfo=UTC)


class FakeTime:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def session() -> Iterator[Session]:
    with clean_session() as s:
        yield s


def stamp(n: int, actor: str = "sre-person", role: str = "sre_oncall") -> Stamp:
    return Stamp(actor=actor, role=role, at=T0 + timedelta(seconds=n))


def detected(incident_id: str = "INC-0001") -> Incident:
    return Incident.detect(
        incident_id=incident_id,
        run_id="RUN-0001",
        service="payments-api",
        group_key="payments-api:burn",
        summary="error budget burning",
        severity="SEV-2",
        by=stamp(0, "detector", "system"),
    )


# ---------- outbox ----------


def test_outbox_claim_done_and_retry(session: Session) -> None:
    clock = FakeTime()
    outbox = SqlOutbox(session, now=clock)
    outbox.enqueue("remediation", "ACT-1", {"n": 1})
    outbox.enqueue("remediation", "ACT-2", {"n": 2})
    [first] = outbox.claim("worker-a", limit=1)
    assert (first.key, first.attempts, dict(first.payload)) == ("ACT-1", 1, {"n": 1})
    [second] = outbox.claim("worker-b", limit=5)
    assert second.key == "ACT-2"
    outbox.done(second.id)  # otherwise its lease expires and it is offered again
    assert outbox.claim("worker-c", limit=5) == []

    outbox.fail(first.id, "cluster busy", retry_in_seconds=30)
    assert outbox.claim("worker-a", limit=5) == []
    clock.now += timedelta(seconds=30)
    [again] = outbox.claim("worker-a", limit=5)
    assert (again.id, again.attempts, again.last_error) == (first.id, 2, "cluster busy")
    outbox.done(again.id)
    clock.now += timedelta(hours=1)
    assert outbox.claim("worker-a", limit=5) == []


# ---------- idempotency ----------


def test_idempotency_keys(session: Session) -> None:
    store = SqlIdempotencyStore(session)
    assert store.get("k-1") is None
    first = StoredResponse(status_code=202, body={"execution_id": "EXE-0001"}, request_hash="h1")
    store.put("k-1", "execute_action", "h1", first)
    store.put(
        "k-1", "execute_action", "h1", StoredResponse(status_code=202, body={"x": 1}, request_hash="h1")
    )
    assert store.get("k-1") == first
    with pytest.raises(IdempotencyKeyReused):
        store.put("k-1", "execute_action", "h2", StoredResponse(status_code=202, body={}, request_hash="h2"))
    store.update("k-1", StoredResponse(status_code=200, body={"state": "applied"}, request_hash="h1"))
    assert dict(store.get("k-1").body) == {"state": "applied"}


# ---------- unit of work ----------


def test_unit_of_work_commits_events_outbox_and_projection_together() -> None:
    with clean_session():
        pass
    factory = SqlUnitOfWork.factory(db_engine())
    incident = detected()
    with factory() as uow:
        uow.events.append(incident.id, list(incident.pending_events), expected_version=0)
        uow.outbox.enqueue("notify", incident.id, {"kind": "opened"})
        uow.projection.update(incident)
    with factory() as uow:
        assert len(uow.events.load("INC-0001")) == 1
        assert [m.key for m in uow.outbox.claim("w", limit=5)] == ["INC-0001"]
        assert uow.projection.get("INC-0001")["status"] == "DETECTED"


def test_unit_of_work_rolls_everything_back_on_error() -> None:
    with clean_session():
        pass
    factory = SqlUnitOfWork.factory(db_engine())
    incident = detected()
    with pytest.raises(RuntimeError), factory() as uow:
        uow.events.append(incident.id, list(incident.pending_events), expected_version=0)
        uow.outbox.enqueue("notify", incident.id, {"kind": "opened"})
        raise RuntimeError("boom")
    with factory() as uow:
        assert uow.events.load("INC-0001") == []
        assert uow.outbox.claim("w", limit=5) == []


# ---------- projection ----------


def test_projection_row_follows_the_aggregate(session: Session) -> None:
    incident = detected()
    incident.start_attribution(stamp(1, "detector", "system"))
    incident.change_severity(level="SEV-1", reason="checkout down", by=stamp(2))
    events = SqlEventStore(session)
    events.append(incident.id, list(incident.pending_events), expected_version=0)
    projection = IncidentProjection(session)
    projection.update(incident)
    row = session.get(IncidentRow, "INC-0001")
    assert (row.status, row.severity, row.severity_reason, row.version) == (
        "ATTRIBUTING",
        "SEV-1",
        "checkout down",
        3,
    )
    assert row.opened_at == T0


def test_projection_rebuild_from_history_equals_the_row(session: Session) -> None:
    incident = detected()
    incident.start_attribution(stamp(1, "detector", "system"))
    incident.decline_attribution(
        reason="insufficient evidence", missing=["spans"], by=stamp(2, "analysis", "system")
    )
    events = SqlEventStore(session)
    events.append(incident.id, list(incident.pending_events), expected_version=0)
    projection = IncidentProjection(session)
    projection.update(incident)
    before = projection.get("INC-0001")

    session.delete(session.get(IncidentRow, "INC-0001"))
    session.flush()
    assert projection.get("INC-0001") is None

    projection.rebuild("INC-0001", events)
    assert projection.get("INC-0001") == before


# ---------- ids ----------


def test_ids_count_per_prefix(session: Session) -> None:
    ids = SqlIdAllocator(session)
    assert [ids.next("INC"), ids.next("INC"), ids.next("PLAN"), ids.next("INC")] == [
        "INC-0001",
        "INC-0002",
        "PLAN-0001",
        "INC-0003",
    ]


# ---------- seed ----------


def test_seed_creates_demo_users_and_kill_switch_once(session: Session) -> None:
    seed_reference_data(session)
    seed_reference_data(session)  # idempotent
    roles = sorted(session.scalars(select(DemoUserRow.role)))
    assert roles == ["agent", "eng_manager", "platform_engineer", "service_owner", "sre_oncall"]
    kill = session.get(SystemSettingRow, "kill_switch")
    assert kill is not None and kill.value is False
