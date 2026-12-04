"""What the guards look at: the target's last change, its controllers, autonomy and approvals."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from chabagan.domain.safety.catalogue import SafetyConfig
from chabagan.domain.safety.levels import AutonomyLevel

_BOT = re.compile(r"\[bot\]|(^|[^a-z])bot($|[^a-z])")
MACHINE_ACTORS = frozenset({"agent", "system", "anonymous"})


def principal_kind(author: str) -> str:
    """human | bot | service_account | unknown, from the author text alone (ET-43)."""
    text = author.strip().lower()
    if not text or text.startswith("unknown"):
        return "unknown"
    if text.startswith("system:serviceaccount:"):
        return "service_account"
    if _BOT.search(text):
        return "bot"
    if "@" in text and not text.rstrip(">").endswith(".local"):
        return "human"
    return "unknown"


@dataclass(frozen=True)
class LastChange:
    """The latest change to the action's target (from the change events)."""

    author: str
    author_kind: str | None  # None: work it out from the author text
    changed_at: datetime  # commit time
    message: str = ""
    is_emergency: bool = False
    change_record: str | None = None


@dataclass(frozen=True)
class Controller:
    """A GitOps controller that may own the target's path."""

    name: str
    kind: str  # "argocd" | "flux"
    owns_target: bool
    self_heal: bool = False
    revert_within_seconds: int | None = None
    interval_seconds: int | None = None
    deny_window_ends: datetime | None = None  # end of an active deny sync window
    backoff_seconds: tuple[int, ...] = ()  # Argo CD self-heal backoff, one entry per revert so far

    def deny_window_active(self, now: datetime) -> bool:
        return self.deny_window_ends is not None and now < self.deny_window_ends

    def revert_after(self, reverts_so_far: int = 0) -> int | None:
        """Seconds until this controller undoes an out-of-band edit; None if it never does."""
        if self.kind == "argocd":
            if not self.self_heal:
                return None
            if self.backoff_seconds:
                return self.backoff_seconds[min(reverts_so_far, len(self.backoff_seconds) - 1)]
            return self.revert_within_seconds if self.revert_within_seconds is not None else 5
        if self.kind == "flux":
            return self.interval_seconds
        return None


@dataclass(frozen=True)
class Approval:
    actor: str
    role: str
    args_hash: str
    decision: str = "approved"

    @property
    def by_named_human(self) -> bool:
        return self.actor not in MACHINE_ACTORS and self.role not in ("agent", "system", "viewer")


@dataclass(frozen=True)
class GuardContext:
    now: datetime  # scenario clock
    config: SafetyConfig
    last_change: LastChange | None
    controllers: list[Controller]
    autonomy: AutonomyLevel  # effective level for this incident and action
    approvals: list[Approval]
    human_principals: frozenset[str] = field(default_factory=frozenset)
