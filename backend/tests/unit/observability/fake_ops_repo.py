"""In-memory stand-in for OpsRepository (A8 unit tests)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any

from chabagan.adapters.observability.alerts import Episode
from chabagan.adapters.observability.requests import MinuteStats, merge_buckets


class FakeOpsRepo:
    def __init__(self) -> None:
        self.heartbeats: dict[tuple[str, str], tuple[datetime, dict[str, Any]]] = {}
        self.rows: list[tuple[Episode, dict[str, Any]]] = []
        self.minutes: dict[tuple[datetime, str], tuple[int, int, list[int]]] = {}
        self.outbox: tuple[int, float | None] = (0, None)
        self.executions: dict[str, int] = {}
        self.paging: dict[str, Any] | None = None
        self.events: dict[str, dict[str, Any]] = {}

    def beat(
        self, component: str, instance_id: str, at: datetime, info: dict[str, Any] | None = None
    ) -> None:
        self.heartbeats[(component, instance_id)] = (at, info or {})

    def latest_heartbeat(self, component: str) -> tuple[str, datetime] | None:
        rows = [(i, at) for (c, i), (at, _) in self.heartbeats.items() if c == component]
        return max(rows, key=lambda r: r[1]) if rows else None

    def cursor(self, component: str) -> int | None:
        hb = self.heartbeats.get((component, "-"))
        return None if hb is None else int(hb[1].get("value", 0))

    def set_cursor(self, component: str, value: int, at: datetime) -> None:
        self.beat(component, "-", at, {"value": value})

    def merge_minutes(self, instance_id: str, minutes: dict[datetime, MinuteStats]) -> None:
        for minute, s in minutes.items():
            r, e, b = self.minutes.get((minute, instance_id), (0, 0, []))
            self.minutes[(minute, instance_id)] = (r + s.requests, e + s.errors, merge_buckets(b, s.buckets))

    def minutes_since(self, since: datetime) -> list[tuple[int, int, list[int]]]:
        return [v for (m, _), v in self.minutes.items() if m >= since]

    def current_episode(self, name: str) -> Episode | None:
        mine = [ep for ep, _ in self.rows if ep.name == name]
        return mine[-1] if mine else None

    def episodes(self, limit: int = 50) -> list[tuple[Episode, dict[str, Any]]]:
        return list(reversed(self.rows))[:limit]

    def save_episode(self, ep: Episode, condition: str, window_seconds: int, recovery_condition: str) -> int:
        meta = {
            "condition": condition,
            "window_seconds": window_seconds,
            "recovery_condition": recovery_condition,
        }
        if ep.id is not None:
            self.rows = [(ep if old.id == ep.id else old, m) for old, m in self.rows]
            return ep.id
        new = replace(ep, id=len(self.rows) + 1)
        self.rows.append((new, meta))
        return new.id  # type: ignore[return-value]

    def outbox_pending(self, now: datetime) -> tuple[int, float | None]:
        return self.outbox

    def execution_counts(self) -> dict[str, int]:
        return dict(self.executions)

    def paging_snapshot_since(self, since: datetime) -> dict[str, Any] | None:
        return self.paging

    def latest_event(self, event_type: str) -> dict[str, Any] | None:
        return self.events.get(event_type)
