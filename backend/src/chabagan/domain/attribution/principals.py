"""Principal classification by rule (never by a list of names). Y8 extends this with merger / squash logic."""

from __future__ import annotations

import re
from collections.abc import Iterable

from chabagan.domain.telemetry.models import ChangeEvent, Principal

_SERVICE_ACCOUNT = re.compile(r"^system:serviceaccount:")
# A "bot" token in the local part: ci-bot@…, renovate[bot]@…, deploy_bot, bot@…
_BOT = re.compile(r"(^|[-_.\[])bot(\]|[-_.]|$)", re.IGNORECASE)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def classify_principal(raw: str | None, known_humans: Iterable[str] = ()) -> Principal | None:
    """Return the principal with its kind; None when the source names nobody."""
    if raw is None or not str(raw).strip():
        return None
    pid = str(raw).strip()
    if pid in set(known_humans):
        return Principal(pid, "human")
    if _SERVICE_ACCOUNT.match(pid):
        return Principal(pid, "service_account")
    local = pid.split("@", 1)[0]
    if _BOT.search(local):
        return Principal(pid, "bot")
    if _EMAIL.match(pid):
        return Principal(pid, "human")
    return Principal(pid, "unknown")


def provenance(change: ChangeEvent) -> str:
    """Who made a change, keeping author, merger, bot and tool apart (R10): never one blended "owner"."""
    raw = change.raw if isinstance(change.raw, dict) else {}
    parts: list[str] = []
    a, m = change.author, change.merged_by
    if a:
        parts.append(f"author {a.id} ({a.kind})")
    if m and (not a or m.id != a.id):
        parts.append(f"merged by {m.id} ({m.kind})")
    if change.squash:
        parts.append("squash-merged: the merge commit hides the original commits")
    if change.signed is False:
        parts.append("unsigned commit: the author name is not verified")
    agent = str(raw.get("user_agent") or "")
    if agent:
        parts.append(f"via {agent}")
    if change.source == "k8s_audit" and not change.sha:
        parts.append("applied to the cluster directly, no Git commit")
    return "; ".join(parts) or "no principal recorded"
