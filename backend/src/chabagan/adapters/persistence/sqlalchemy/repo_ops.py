"""Ops repository (Ariful): heartbeats, alert episodes, per-minute platform stats, and read-only
signals from other owners' tables (outbox, executions, indicator snapshots, history events).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from chabagan.adapters.observability.alerts import Episode
from chabagan.adapters.observability.requests import MinuteStats, merge_buckets, percentile_ms
from chabagan.adapters.persistence.sqlalchemy.models.analysis import IndicatorSnapshotRow
from chabagan.adapters.persistence.sqlalchemy.models.decisions import ExecutionRow
from chabagan.adapters.persistence.sqlalchemy.models.incidents import HistoryEventRow, OutboxRow
from chabagan.adapters.persistence.sqlalchemy.models.ops import AlertRow, HeartbeatRow, PlatformMinuteRow


def _utc(at: datetime | None) -> datetime | None:
    """SQLite drops the time zone; every value read back is treated as UTC."""
    if at is None:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


class OpsRepository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # ---------- heartbeats ----------
    def beat(
        self, component: str, instance_id: str, at: datetime, info: dict[str, Any] | None = None
    ) -> None:
        with Session(self.engine) as s, s.begin():
            row = s.get(HeartbeatRow, (component, instance_id))
            if row is None:
                s.add(
                    HeartbeatRow(component=component, instance_id=instance_id, last_seen=at, info=info or {})
                )
            else:
                row.last_seen = at
                row.info = info or {}

    def latest_heartbeat(self, component: str) -> tuple[str, datetime] | None:
        with Session(self.engine) as s:
            row = (
                s.execute(
                    select(HeartbeatRow)
                    .where(HeartbeatRow.component == component)
                    .order_by(HeartbeatRow.last_seen.desc())
                )
                .scalars()
                .first()
            )
            return None if row is None else (row.instance_id, _utc(row.last_seen))  # type: ignore[return-value]

    def cursor(self, component: str) -> int | None:
        """A small persisted counter (e.g. the last history event id an alert has seen)."""
        with Session(self.engine) as s:
            row = s.get(HeartbeatRow, (component, "-"))
            return None if row is None else int((row.info or {}).get("value", 0))

    def set_cursor(self, component: str, value: int, at: datetime) -> None:
        self.beat(component, "-", at, {"value": value})

    # ---------- own request stats ----------
    def merge_minutes(self, instance_id: str, minutes: dict[datetime, MinuteStats]) -> None:
        if not minutes:
            return
        with Session(self.engine) as s, s.begin():
            for minute, stats in minutes.items():
                row = s.get(PlatformMinuteRow, (minute, instance_id))
                if row is None:
                    row = PlatformMinuteRow(
                        minute=minute, instance_id=instance_id, requests=0, errors=0, buckets=[]
                    )
                    s.add(row)
                row.requests = (row.requests or 0) + stats.requests
                row.errors = (row.errors or 0) + stats.errors
                row.buckets = merge_buckets(list(row.buckets or []), stats.buckets)
                row.p95_ms = percentile_ms(row.buckets, 0.95)

    def minutes_since(self, since: datetime) -> list[tuple[int, int, list[int]]]:
        with Session(self.engine) as s:
            rows = (
                s.execute(select(PlatformMinuteRow).where(PlatformMinuteRow.minute >= since)).scalars().all()
            )
            return [(r.requests, r.errors, list(r.buckets or [])) for r in rows]

    # ---------- alerts ----------
    def current_episode(self, name: str) -> Episode | None:
        with Session(self.engine) as s:
            row = (
                s.execute(select(AlertRow).where(AlertRow.name == name).order_by(AlertRow.id.desc()))
                .scalars()
                .first()
            )
            return None if row is None else _episode(row)

    def episodes(self, limit: int = 50) -> list[tuple[Episode, dict[str, Any]]]:
        with Session(self.engine) as s:
            rows = s.execute(select(AlertRow).order_by(AlertRow.id.desc()).limit(limit)).scalars().all()
            return [
                (
                    _episode(r),
                    {
                        "condition": r.condition,
                        "window_seconds": r.window_seconds,
                        "recovery_condition": r.recovery_condition,
                    },
                )
                for r in rows
            ]

    def save_episode(self, ep: Episode, condition: str, window_seconds: int, recovery_condition: str) -> int:
        with Session(self.engine) as s, s.begin():
            row = s.get(AlertRow, ep.id) if ep.id is not None else None
            if row is None:
                row = AlertRow(
                    name=ep.name,
                    condition=condition,
                    window_seconds=window_seconds,
                    recovery_condition=recovery_condition,
                    fired_at=ep.fired_at,
                )
                s.add(row)
            row.state = ep.state
            row.last_true_at = ep.last_true_at
            row.cleared_at = ep.cleared_at
            row.evidence = ep.evidence
            s.flush()
            return int(row.id)

    # ---------- signals read from other owners' tables ----------
    def outbox_pending(self, now: datetime) -> tuple[int, float | None]:
        """Pending rows and the age in seconds of the oldest one."""
        with Session(self.engine) as s:
            depth, oldest = s.execute(
                select(func.count(OutboxRow.id), func.min(OutboxRow.created_at)).where(
                    OutboxRow.done_at.is_(None)
                )
            ).one()
            oldest = _utc(oldest)
            return int(depth or 0), (None if oldest is None else max(0.0, (now - oldest).total_seconds()))

    def execution_counts(self) -> dict[str, int]:
        with Session(self.engine) as s:
            rows = s.execute(select(ExecutionRow.status, func.count()).group_by(ExecutionRow.status)).all()
            return {str(status): int(n) for status, n in rows}

    def paging_snapshot_since(self, since: datetime) -> dict[str, Any] | None:
        """The newest indicator snapshot computed since `since` whose decision was to page."""
        with Session(self.engine) as s:
            rows = (
                s.execute(
                    select(IndicatorSnapshotRow)
                    .where(IndicatorSnapshotRow.computed_at >= since)
                    .order_by(IndicatorSnapshotRow.computed_at.desc())
                    .limit(200)
                )
                .scalars()
                .all()
            )
            for r in rows:
                decision = (r.body or {}).get("decision") or {}
                if decision.get("page"):
                    return {
                        "snapshot_id": r.id,
                        "run_id": r.run_id,
                        "service": r.service,
                        "as_of": _utc(r.as_of).isoformat() if r.as_of else None,  # type: ignore[union-attr]
                        "fired_tiers": decision.get("fired_tiers"),
                        "reason": decision.get("reason"),
                    }
            return None

    def latest_event(self, event_type: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            row = (
                s.execute(
                    select(HistoryEventRow)
                    .where(HistoryEventRow.event_type == event_type)
                    .order_by(HistoryEventRow.id.desc())
                )
                .scalars()
                .first()
            )
            if row is None:
                return None
            return {
                "event_id": int(row.id),
                "record_id": row.record_id,
                "stream_id": row.stream_id,
                "at": _utc(row.at).isoformat() if row.at else None,
                "actor": row.actor,
                "note": row.note,
            }  # type: ignore[union-attr]


def _episode(r: AlertRow) -> Episode:
    return Episode(
        name=r.name,
        state=r.state,
        fired_at=_utc(r.fired_at),
        last_true_at=_utc(r.last_true_at),  # type: ignore[arg-type]
        cleared_at=_utc(r.cleared_at),
        evidence=dict(r.evidence or {}),
        id=int(r.id),
    )


def ago(now: datetime, seconds: float) -> datetime:
    return now - timedelta(seconds=seconds)
