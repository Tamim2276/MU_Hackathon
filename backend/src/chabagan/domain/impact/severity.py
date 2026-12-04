"""Severity from measured impact (BUILD_PLAN 4.10, Y6 S3). First match wins; report counts never count.

1. edge SLI tier fired with action page   -> SEV-1 (reason names tier, windows, factor)
2. tier fired with action ticket           -> SEV-2 ("budget burning slowly")
3. damage confined to a subset             -> SEV-2 (subset named), while the edge is not paging
4. config / health anomaly, no user impact -> SEV-3
5. evidence insufficient                   -> UNATTRIBUTED (the measured level kept in impact_severity)
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

LEVELS = ("SEV-1", "SEV-2", "SEV-3", "UNATTRIBUTED")


@dataclass(frozen=True)
class SeverityDecision:
    """BUILD_PLAN 4.5 `SeverityDecision` (+ the measured level when the label is UNATTRIBUTED)."""

    level: str
    reason: str
    impact_severity: str | None = None
    rule: int = 0  # which policy line matched (1-5)


@dataclass(frozen=True)
class Subset:
    kind: str  # "canary" | "pod" | "route" | "merchant" | "internal_dependency"
    name: str
    detail: str = ""


def _window(value: Any) -> str:
    return str(value) if value is not None else "?"


def _burn(value: Any) -> str:
    return f"{value:.3g}x" if isinstance(value, int | float) else "?"


def _tier_text(t: Mapping[str, Any]) -> str:
    """e.g. "tier 1 fired: 1h 142x and 5m 150x >= 14.4x (page)"."""
    return (
        f"tier {t.get('tier')} fired: {_window(t.get('long'))} {_burn(t.get('long_burn'))} and "
        f"{_window(t.get('short'))} {_burn(t.get('short_burn'))} >= {t.get('factor'):g}x ({t.get('action')})"
    )


def decide_severity(
    *,
    edge_service: bool,
    tiers: Sequence[Mapping[str, Any]],
    subsets: Iterable[Subset],
    subset_kinds: Iterable[str],
    anomaly: str | None,
    user_visible_errors: int,
    attribution_support: str | None,
) -> SeverityDecision:
    """`tiers`: snapshot tier results (tier, long, short, factor, action, long_burn, short_burn, fired)."""
    allowed = set(subset_kinds)
    fired = [t for t in tiers if t.get("fired")] if edge_service else []
    pages = [t for t in fired if t.get("action") == "page"]
    tickets = [t for t in fired if t.get("action") == "ticket"]
    picked = [s for s in subsets if s.kind in allowed]
    if pages:
        measured = SeverityDecision("SEV-1", _tier_text(pages[0]), rule=1)
    elif tickets:
        measured = SeverityDecision("SEV-2", _tier_text(tickets[0]) + ": budget burning slowly", rule=2)
    elif picked:
        s = picked[0]
        extra = f" ({s.detail})" if s.detail else ""
        measured = SeverityDecision(
            "SEV-2", f"degradation confined to {s.kind} {s.name}{extra}; edge SLI not paging", rule=3
        )
    elif anomaly:
        measured = SeverityDecision("SEV-3", f"{anomaly}; no measured user impact", rule=4)
    elif user_visible_errors and not edge_service:
        measured = SeverityDecision("SEV-3", "errors off the edge path; users are not affected", rule=4)
    else:
        measured = SeverityDecision("SEV-3", "no tier fired and no subset failing", rule=4)
    if attribution_support == "insufficient":
        return SeverityDecision(
            "UNATTRIBUTED",
            f"evidence insufficient to name a cause; measured impact is {measured.level}: {measured.reason}",
            impact_severity=measured.level,
            rule=5,
        )
    return SeverityDecision(measured.level, measured.reason, measured.level, measured.rule)


# ---- alert grouping (scenario O) ------------------------------------------------------------------------


@dataclass(frozen=True)
class Alert:
    id: str
    at: datetime
    signature: str  # upstream failure signature, e.g. "UO:ledger-service"


@dataclass(frozen=True)
class AlertGroup:
    primary: str
    signature: str
    related_alerts: list[str] = field(default_factory=list)


def group_alerts(alerts: Iterable[Alert], window: timedelta) -> list[AlertGroup]:
    """Alerts within `window` of a group's first alert that share its signature join it as related alerts."""
    groups: list[tuple[datetime, AlertGroup]] = []
    for a in sorted(alerts, key=lambda x: (x.at, x.id)):
        home = next((g for start, g in groups if g.signature == a.signature and a.at - start <= window), None)
        if home is None:
            groups.append((a.at, AlertGroup(a.id, a.signature)))
        else:
            home.related_alerts.append(a.id)
    return [g for _, g in groups]
