"""Platform self-observability service (A8): the three alerts, platform tiles and the own SLO.

Reads through OpsRepository (shared store), so the API instances and the worker see the same state.
The API also evaluates `worker_stalled` itself (dead-man's switch), which is what makes that alert
fire when the worker is dead.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from chabagan.adapters.observability.alerts import AlertDefinition, Check, Episode, definitions, step
from chabagan.adapters.observability.requests import OwnSlo, RequestStats, own_slo

log = logging.getLogger("ops")

CURSOR_COMPONENT = "alert-cursor:self_heal_reverted"


@dataclass(frozen=True)
class OpsConfig:
    worker_stall_seconds: int = 60
    heartbeat_stale_seconds: int = 30
    slo_availability: float = 0.99
    slo_p95_ms: float = 500.0
    slo_window_minutes: int = 60

    @classmethod
    def from_platform(cls, platform: dict[str, Any]) -> OpsConfig:
        alerts = platform.get("alerts") or {}
        slo = platform.get("self_slo") or {}
        window = str(slo.get("window", "1h")).strip().lower()
        minutes = int(window[:-1]) * 60 if window.endswith("h") else int(window.rstrip("m") or 60)
        return cls(
            worker_stall_seconds=int(alerts.get("worker_stall_seconds", 60)),
            heartbeat_stale_seconds=int(alerts.get("heartbeat_stale_seconds", 30)),
            slo_availability=float(slo.get("availability", 0.99)),
            slo_p95_ms=float(slo.get("p95_ms", 500)),
            slo_window_minutes=minutes,
        )


class OpsService:
    def __init__(
        self,
        repo: Any,
        cfg: OpsConfig,
        instance_id: str,
        stats: RequestStats | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.repo = repo
        self.cfg = cfg
        self.instance_id = instance_id
        self.stats = stats
        self._now = now or (lambda: datetime.now(UTC))
        self.defs: dict[str, AlertDefinition] = {
            d.name: d for d in definitions(cfg.worker_stall_seconds, cfg.heartbeat_stale_seconds)
        }

    # ---------- conditions ----------
    def _check(self, name: str, now: datetime) -> Check:
        if name == "page_burn":
            snap = self.repo.paging_snapshot_since(now - timedelta(seconds=300))
            return Check(snap is not None, snap or {"paging_snapshots_last_5_min": 0})
        if name == "worker_stalled":
            hb = self.repo.latest_heartbeat("worker")
            age = None if hb is None else (now - hb[1]).total_seconds()
            depth, oldest = self.repo.outbox_pending(now)
            stale = age is None or age > self.cfg.heartbeat_stale_seconds
            stuck = oldest is not None and oldest > self.cfg.worker_stall_seconds
            return Check(
                stale or stuck,
                {
                    "heartbeat_age_s": None if age is None else round(age, 1),
                    "heartbeat_instance": None if hb is None else hb[0],
                    "outbox_depth": depth,
                    "outbox_oldest_age_s": None if oldest is None else round(oldest, 1),
                    "why": "no worker heartbeat"
                    if hb is None
                    else ("heartbeat stale" if stale else ("outbox too old" if stuck else "healthy")),
                },
            )
        if name == "self_heal_reverted_platform_action":
            latest = self.repo.latest_event("self_heal_reverted")
            cursor_hb = self.repo.cursor(CURSOR_COMPONENT)
            seen = int(cursor_hb or 0)
            if latest is None or latest["event_id"] <= seen:
                return Check(False, {"new_reverts": 0, "last_seen_event_id": seen})
            self.repo.set_cursor(CURSOR_COMPONENT, latest["event_id"], now)
            return Check(True, latest)
        raise KeyError(name)

    # ---------- evaluation ----------
    def evaluate(self, only: list[str] | None = None) -> list[Episode | None]:
        """Evaluate the alerts (all, or `only`) and store every transition. Returns the current episodes."""
        now = self._now()
        out: list[Episode | None] = []
        for name, defn in self.defs.items():
            if only and name not in only:
                out.append(self.repo.current_episode(name))
                continue
            current = self.repo.current_episode(name)
            try:
                result = step(defn, current, self._check(name, now), now)
            except Exception:  # one broken signal must not stop the other alerts
                log.exception("alert %s evaluation failed", name)
                out.append(current)
                continue
            if result.kind in ("fire", "keep", "clear") and result.episode is not None:
                ep = result.episode
                new_id = self.repo.save_episode(
                    ep, defn.condition, defn.window_seconds, defn.recovery_condition
                )
                out.append(Episode(**{**ep.__dict__, "id": new_id}))
                if result.kind != "keep":
                    log.info("alert %s %s", name, "FIRED" if result.kind == "fire" else "cleared")
            else:
                out.append(current)
        return out

    # ---------- read models for the API ----------
    def alert_states(self) -> list[dict[str, Any]]:
        states = []
        for name in self.defs:
            ep = self.repo.current_episode(name)
            states.append(
                {
                    "name": name,
                    "state": "ok" if ep is None else ep.state,
                    "fired_at": None if ep is None else _iso(ep.fired_at),
                    "cleared_at": None if ep is None or ep.cleared_at is None else _iso(ep.cleared_at),
                }
            )
        return states

    def alerts_detail(self) -> dict[str, Any]:
        """GET /alerts: every definition with its current state, plus the recent episodes with evidence."""
        current = {s["name"]: s for s in self.alert_states()}
        return {
            "alerts": [
                {
                    **current[d.name],
                    "condition": d.condition,
                    "window_seconds": d.window_seconds,
                    "recovery_condition": d.recovery_condition,
                    "recovery_seconds": d.recovery_seconds,
                }
                for d in self.defs.values()
            ],
            "episodes": [
                {
                    "id": ep.id,
                    "name": ep.name,
                    "state": ep.state,
                    "fired_at": _iso(ep.fired_at),
                    "cleared_at": None if ep.cleared_at is None else _iso(ep.cleared_at),
                    "last_true_at": _iso(ep.last_true_at),
                    "evidence": ep.evidence,
                    **meta,
                }
                for ep, meta in self.repo.episodes()
            ],
        }

    def own_slo(self) -> OwnSlo:
        now = self._now()
        window_start = now - timedelta(minutes=self.cfg.slo_window_minutes)
        minutes = self.repo.minutes_since(window_start)
        recent = self.repo.minutes_since(now - timedelta(minutes=5))
        if self.stats is not None:  # this instance's not-yet-flushed minutes, so the tile is live
            pending = [(m.requests, m.errors, m.buckets) for m in self.stats.pending().values()]
            minutes = minutes + pending
            recent = recent + pending
        return own_slo(
            minutes,
            self.cfg.slo_window_minutes,
            self.cfg.slo_availability,
            self.cfg.slo_p95_ms,
            rate_minutes=5,
            recent=recent,
        )

    def platform_tiles(self) -> dict[str, Any]:
        now = self._now()
        hb = self.repo.latest_heartbeat("worker")
        age = None if hb is None else round((now - hb[1]).total_seconds(), 1)
        depth, oldest = self.repo.outbox_pending(now)
        counts = self.repo.execution_counts()
        slo = self.own_slo()
        return {
            "worker": {
                "healthy": None if age is None else age <= self.cfg.heartbeat_stale_seconds,
                "heartbeat_age_s": age,
            },
            "outbox": {"depth": depth, "oldest_age_s": None if oldest is None else round(oldest, 1)},
            "actions": {
                "succeeded": counts.get("applied", 0) + counts.get("compensated", 0),
                "failed": counts.get("failed", 0),
            },
            "api": {
                "request_rate_per_s": None
                if slo.request_rate_per_s is None
                else round(slo.request_rate_per_s, 2),
                "p95_ms": slo.p95_ms,
            },
        }

    def status_block(self) -> dict[str, Any]:
        """Extra fields for /system/status: worker heartbeat age and the platform's own SLO."""
        tiles = self.platform_tiles()
        slo = self.own_slo()
        return {
            "worker_heartbeat_age_s": tiles["worker"]["heartbeat_age_s"],
            "worker": tiles["worker"],
            "self_slo": {
                "window_minutes": slo.window_minutes,
                "requests": slo.requests,
                "errors": slo.errors,
                "availability": slo.availability,
                "p95_ms": slo.p95_ms,
                "objective": slo.objective,
                "p95_target_ms": slo.p95_target_ms,
                "met": slo.met,
            },
            "alerts": self.alert_states(),
        }


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).isoformat().replace("+00:00", "Z")
