"""Burn rate, the multi-window ladder and the error budget (BUILD_PLAN 4.8).

    burn(window) = error_rate(window) / (1 - objective)
    tier fires   = burn(long) >= factor AND burn(short) >= factor     (both windows together)

When the data is shorter than a window, `long_window_assumption` decides:
    sustained    the observed rate held over the whole window (Appendix C reading)
    clean_prior  the time before the data was error-free: rate × data_seconds / window_seconds
    require_data the tier is "insufficient data" and does not fire
Both numbers (sustained and clean_prior) are always kept so the snapshot can show them side by side.
Every tier produces a recorded decision, fired or not.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from chabagan.domain.shared.time import format_duration
from chabagan.domain.slo.config import SloConfig, Tier

SECONDS_PER_DAY = 86_400


@dataclass(frozen=True)
class WindowStats:
    """User-visible counts for one look-back window, and how much of the window had data."""

    window: timedelta
    kept: int
    errors: int
    covered: timedelta  # data actually available inside the window
    requests: int | None = None  # timeslice SLIs: kept/errors count minutes; the guard counts requests

    @property
    def events(self) -> int:
        """What the low-traffic guard counts: requests (timeslices) or kept events (occurrences)."""
        return self.kept if self.requests is None else self.requests

    @property
    def error_rate(self) -> float | None:
        return None if self.kept == 0 else self.errors / self.kept

    @property
    def full(self) -> bool:
        return self.covered >= self.window


@dataclass(frozen=True)
class WindowBurn:
    window: timedelta
    burn: float | None  # the value that drives the decision
    sustained: float | None
    clean_prior: float | None
    events: int
    full: bool
    insufficient: bool


@dataclass(frozen=True)
class TierResult:
    tier: int
    long: timedelta
    short: timedelta
    factor: float
    long_burn: float | None
    short_burn: float | None
    fired: bool
    action: str
    note: str
    long_clean_prior: float | None = None
    short_clean_prior: float | None = None


@dataclass(frozen=True)
class Budget:
    allowed_failures: float
    consumed: int
    consumed_pct: float
    remaining_pct: float


def burn_of(stats: WindowStats, allowed_error_rate: float, assumption: str) -> WindowBurn:
    rate = stats.error_rate
    if rate is None:
        return WindowBurn(stats.window, None, None, None, stats.events, stats.full, True)
    sustained = rate / allowed_error_rate
    window_s = stats.window.total_seconds()
    share = 1.0 if stats.full else min(1.0, stats.covered.total_seconds() / window_s)
    clean = sustained * share
    if stats.full:
        return WindowBurn(stats.window, sustained, sustained, sustained, stats.events, True, False)
    if assumption == "require_data":
        return WindowBurn(stats.window, None, sustained, clean, stats.events, False, True)
    chosen = clean if assumption == "clean_prior" else sustained
    return WindowBurn(stats.window, chosen, sustained, clean, stats.events, False, False)


def _r(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.3g}x"


def evaluate_ladder(cfg: SloConfig, windows: dict[timedelta, WindowStats]) -> list[TierResult]:
    """Evaluate every tier in config order; nothing assumes four tiers (ET-09)."""
    allowed = cfg.allowed_error_rate
    out: list[TierResult] = []
    for t in cfg.ladder:
        lb = burn_of(windows[t.long], allowed, cfg.long_window_assumption)
        sb = burn_of(windows[t.short], allowed, cfg.long_window_assumption)
        out.append(_tier(cfg, t, lb, sb))
    return out


def _tier(cfg: SloConfig, t: Tier, lb: WindowBurn, sb: WindowBurn) -> TierResult:
    notes: list[str] = []
    low_traffic = sb.events < cfg.min_events_short or lb.events < cfg.min_events_long
    if lb.insufficient or sb.insufficient:
        notes.append("insufficient data" + ("" if lb.events or sb.events else ": no events"))
        fired = False
    else:
        crossed = lb.burn is not None and sb.burn is not None and lb.burn >= t.factor and sb.burn >= t.factor
        fired = crossed and not low_traffic
        if crossed and low_traffic:
            notes.append(
                f"low traffic — review (short {sb.events} < {cfg.min_events_short} or "
                f"long {lb.events} < {cfg.min_events_long} events)"
            )
    if not lb.full:
        other = lb.clean_prior if cfg.long_window_assumption != "clean_prior" else lb.sustained
        other_name = "clean_prior" if cfg.long_window_assumption != "clean_prior" else "sustained"
        notes.append(
            f"long window {format_duration(t.long)} has partial data; {cfg.long_window_assumption} "
            f"{_r(lb.sustained if cfg.long_window_assumption == 'sustained' else lb.burn)}, "
            f"{other_name} {_r(other)}"
        )
    return TierResult(
        tier=t.tier,
        long=t.long,
        short=t.short,
        factor=t.factor,
        long_burn=lb.burn,
        short_burn=sb.burn,
        fired=fired,
        action=t.action,
        note="; ".join(notes),
        long_clean_prior=lb.clean_prior,
        short_clean_prior=sb.clean_prior,
    )


def tier_reason(t: TierResult, assumption: str) -> str:
    """e.g. "tier 1 fired: 1h 142x and 5m 142x >= 14.4x (assumption: sustained)"."""
    return (
        f"tier {t.tier} fired: {format_duration(t.long)} {_r(t.long_burn)} and "
        f"{format_duration(t.short)} {_r(t.short_burn)} >= {t.factor:g}x (assumption: {assumption})"
    )


def error_budget(cfg: SloConfig, requests_per_second: float, user_visible_errors: int) -> Budget:
    """allowed = (1 - objective) × rps × window seconds; consumed = user-visible errors."""
    allowed = cfg.allowed_error_rate * requests_per_second * cfg.window_days * SECONDS_PER_DAY
    pct = 100.0 * user_visible_errors / allowed if allowed > 0 else 100.0
    return Budget(round(allowed, 6), user_visible_errors, round(pct, 4), round(max(0.0, 100.0 - pct), 4))
