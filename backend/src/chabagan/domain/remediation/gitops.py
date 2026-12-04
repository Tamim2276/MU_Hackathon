"""GitOps facts, pure: does a controller own a target, and is a deny sync window open (plan 4.12)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from chabagan.domain.shared.time import parse_duration
from chabagan.domain.telemetry.models import ControllerInfo, SyncWindow


def owns(controller: ControllerInfo, repo: str | None, path: str | None) -> bool:
    """The controller's path is the change's repository, or a prefix of repository/path."""
    root = (controller.path or "").strip("/")
    if not root:
        return False
    full = "/".join(p.strip("/") for p in (repo, path) if p)
    return (repo or "").strip("/") == root or full == root or full.startswith(root + "/")


def deny_window_end(window: SyncWindow, now: datetime) -> datetime | None:
    """End of the deny window `now` falls in, or None. Daily schedules ("M H * * *") only;
    any other schedule counts as closed, so the self-heal guard keeps refusing out-of-band edits."""
    if window.kind != "deny":
        return None
    parts = window.schedule.split()
    if len(parts) != 5 or parts[2:] != ["*", "*", "*"] or not (parts[0].isdigit() and parts[1].isdigit()):
        return None
    try:
        length = parse_duration(window.duration)
        zone = ZoneInfo(window.timezone) if window.timezone else UTC
    except (ValueError, KeyError):
        return None
    local = now.astimezone(zone)
    start = local.replace(hour=int(parts[1]), minute=int(parts[0]), second=0, microsecond=0)
    for begin in (start - timedelta(days=1), start):
        if begin <= local < begin + length:
            return (begin + length).astimezone(UTC)
    return None


def active_deny_end(controller: ControllerInfo, now: datetime) -> datetime | None:
    """Latest end among the deny windows open now that apply to this controller's app."""
    ends = [
        end
        for w in controller.sync_windows
        if not w.applications or controller.app in w.applications
        if (end := deny_window_end(w, now)) is not None
    ]
    return max(ends, default=None)
