"""dashboard_data(): per-service tiles for Ariful's /dashboard/summary router (Y4 S3).

One tile per configured service from the newest snapshot of the newest run that has one: request rate,
user-visible error rate, burn with windows, budget remaining, removed per exclusion rule.
"""

from __future__ import annotations

from typing import Any

from chabagan.application.ports.analysis import SloConfigSource, SnapshotStore
from chabagan.application.ports.telemetry import RunRepository


def dashboard_data(
    runs: RunRepository, snapshots: SnapshotStore, config: SloConfigSource
) -> list[dict[str, Any]]:
    _, cfg = config.current()
    tiles: list[dict[str, Any]] = []
    all_runs = list(reversed(runs.list()))
    for service in sorted(cfg.services):
        for run in all_runs:
            snap = snapshots.latest(run.id, service)
            if snap is None:
                continue
            tiers = snap.get("tiers") or []
            first = tiers[0] if tiers else {}
            fired = [t["tier"] for t in tiers if t.get("fired")]
            minutes = (snap.get("assumption") or {}).get("data_minutes") or 0
            seen = (snap.get("totals") or {}).get("seen") or 0
            short_minutes = min(minutes, 5) if minutes else 0
            tiles.append(
                {
                    "service": service,
                    "run_id": run.id,
                    "as_of": snap.get("as_of"),
                    "snapshot_id": snap.get("id"),
                    "config_version": snap.get("config_version"),
                    "request_rate_per_s": round(seen / (minutes * 60), 2) if minutes else None,
                    "user_visible_error_rate": snap.get("error_rate"),
                    "sli": snap.get("sli"),
                    "burn": {
                        "short": {"window": first.get("short"), "value": first.get("short_burn")},
                        "long": {"window": first.get("long"), "value": first.get("long_burn")},
                        "tier_fired": fired[0] if fired else None,
                    },
                    "budget_remaining_pct": (snap.get("budget") or {}).get("remaining_pct"),
                    "excluded": {e["rule_id"]: e["removed"] for e in snap.get("exclusions") or []},
                    "no_data": snap.get("no_data"),
                    "short_window_minutes_of_data": short_minutes,
                }
            )
            break
    return tiles
