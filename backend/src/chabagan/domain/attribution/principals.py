"""Principal classification by rule (never by a list of names). Y8 extends this with merger / squash logic."""

from __future__ import annotations

import re
from collections.abc import Iterable

from chabagan.domain.telemetry.models import Principal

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
