"""IndicatorEvaluator over 72 h of counters (R8, BUILD_PLAN 4.8), and the router that picks a path per run.

Advanced runs (I–Q and variants) carry cumulative counters, not request rows. Every ladder window is real here
(no long-window assumption is needed unless a scrape gap falls inside it). The snapshot has the same shape as
the request path, with `path: "counters"`, both budgeting readings (occurrences and timeslices), the scrape
gaps, and the first minute any tier fired.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from chabagan.application.ports.analysis import IndicatorEvaluator, SloConfigSource
from chabagan.application.ports.clock import Clock
from chabagan.application.ports.telemetry import MetricsQuery, RunRepository
from chabagan.domain.shared.errors import NotFound
from chabagan.domain.shared.time import format_duration
from chabagan.domain.slo import counter_sli
from chabagan.domain.slo.burn import burn_of, error_budget, evaluate_ladder, tier_reason
from chabagan.domain.slo.config import SloConfig
from chabagan.domain.slo.counter_sli import SliSeries
from chabagan.domain.slo.snapshot import IndicatorSnapshot

COUNTER_KINDS = ("advanced", "variant")
COUNTER_NAMES = (counter_sli.REQUESTS, counter_sli.LATENCY_BUCKET, counter_sli.MERCHANT_REQUESTS)
SUBSET_KINDS = ("merchant", "route")


def _r(x: float | None, digits: int = 6) -> float | None:
    return None if x is None else round(x, digits)


class CounterPathEvaluator:
    def __init__(
        self, metrics: MetricsQuery, runs: RunRepository, clock: Clock, config: SloConfigSource
    ) -> None:
        self.metrics = metrics
        self.runs = runs
        self.clock = clock
        self.config = config
        self._series: dict[str, tuple[list[Any], list[str]]] = {}
        self.queries_issued = 0

    # -- data ------------------------------------------------------------------------------------------------

    def series(self, run_id: str) -> tuple[list[Any], list[str]]:
        """All counters a run needs (stored data never changes after ingest, so it is read once per run)."""
        if run_id not in self._series:
            rows: list[Any] = []
            gaps: list[str] = []
            for name in COUNTER_NAMES:
                res = self.metrics.counters(run_id, name)
                self.queries_issued += 1
                rows += list(res.items)
                gaps += list(res.gaps)
            self._series[run_id] = (rows, gaps)
        return self._series[run_id]

    def subjects(self, run_id: str, service: str) -> dict[str, list[str]]:
        rows, _ = self.series(run_id)
        _, cfgset = self.config.current()
        cfg = cfgset.for_service(service)
        return {
            "latency": [cfg.latency.route] if cfg.latency else [],
            "merchant": counter_sli.merchants(rows),
            "route": counter_sli.routes(rows, service),
        }

    def sli(self, run_id: str, cfg: SloConfig, kind: str, subject: str | None) -> tuple[SliSeries, SloConfig]:
        """The SLI series and the config it is judged by (objective and budgeting method of that SLI)."""
        rows, _ = self.series(run_id)
        if kind == "availability":
            return counter_sli.availability(rows, cfg.service, cfg.allowed_error_rate), cfg
        if kind == "latency":
            if cfg.latency is None:
                raise NotFound("latency SLO", cfg.service)
            lat = cfg.latency
            series = counter_sli.latency(
                rows, cfg.service, subject or lat.route, lat.threshold_ms, lat.bad_minute_share
            )
            return series, replace(cfg, objective=lat.objective, budgeting=lat.budgeting)
        if kind == "merchant" and subject:
            return counter_sli.merchant(rows, subject, cfg.allowed_error_rate), replace(
                cfg, budgeting="occurrences"
            )
        if kind == "route" and subject:
            return counter_sli.route(rows, cfg.service, subject, cfg.allowed_error_rate), replace(
                cfg, budgeting="occurrences"
            )
        raise NotFound("indicator", f"{kind}:{subject}")

    # -- evaluation ------------------------------------------------------------------------------------------

    def evaluate(
        self,
        run_id: str,
        service: str,
        at: datetime | None = None,
        kind: str = "availability",
        subject: str | None = None,
    ) -> IndicatorSnapshot:
        version, cfgset = self.config.current()
        base = cfgset.for_service(service)
        run = self.runs.get(run_id)
        if run is None:
            raise NotFound("run", run_id)
        sli, cfg = self.sli(run_id, base, kind, subject)
        as_of = at or self.clock.now(run_id)
        windows = sorted({t.long for t in cfg.ladder} | {t.short for t in cfg.ladder})
        method = cfg.budgeting
        if sli.empty:
            return self._no_data(
                run_id, cfg, kind, subject, as_of, version, sli, "no series for this indicator"
            )
        end = sli.good.index_at(as_of)
        by_window = {w: sli.stats(end, w, method) for w in windows}
        tiers = evaluate_ladder(cfg, by_window)
        shortest, longest = windows[0], windows[-1]
        short = by_window[shortest]
        if short.covered.total_seconds() == 0:
            return self._no_data(
                run_id,
                cfg,
                kind,
                subject,
                as_of,
                version,
                sli,
                f"no data in the last {format_duration(shortest)}",
            )
        occ = sli.stats(end, longest, "occurrences")
        ts = sli.stats(end, longest, "timeslices")
        main = occ if method == "occurrences" else ts
        rate = main.error_rate
        single = burn_of(short, cfg.allowed_error_rate, cfg.long_window_assumption)
        first = self._firing_since(sli, cfg, windows, end, method)
        gap_ranges = [
            f"scrape gap {sli.good.time_of(a).isoformat()} to {sli.good.time_of(b).isoformat()} "
            f"({b - a + 1} min): no data, never zero errors"
            for a, b in sli.good.gaps()
        ]
        budget = error_budget(cfg, cfgset.requests_per_second, occ.errors) if kind == "availability" else None
        return IndicatorSnapshot(
            run_id=run_id,
            service=cfg.service,
            kind=kind,
            subject=subject,
            as_of=as_of,
            path="counters",
            objective=cfg.objective,
            sli=_r(None if rate is None else 1 - rate),
            error_rate=_r(rate),
            totals={
                "window": format_duration(longest),
                "budgeting": method,
                "user_visible": occ.kept,
                "user_visible_errors": occ.errors,
                "occurrences": {"events": occ.kept, "bad": occ.errors, "error_rate": _r(occ.error_rate)},
                "timeslices": {
                    "minutes": ts.kept,
                    "bad_minutes": ts.errors,
                    "bad_minute_share": _r(ts.error_rate),
                    "minute_is_bad_above": sli.bad_minute_share,
                },
                "series_used": sli.series_used,
            },
            exclusions=[],
            single_window_burn={
                "window": format_duration(shortest),
                "burn": _r(single.burn, 4),
                "events": single.events,
            },
            tiers=tiers,
            assumption={
                "mode": cfg.long_window_assumption,
                "data_minutes": len(sli.good),
                "note": "72 h of 1-minute counters: every window is real data"
                + (
                    "; windows that cross a scrape gap are computed from the remaining points"
                    if gap_ranges
                    else ""
                ),
            },
            budget=budget,
            other_path={"path": "counters", "note": "one counter source in this run"},
            decision=self._decision(cfg, kind, subject, tiers, first, sli),
            no_data=False,
            config_version=version,
            gaps=sli.gaps + gap_ranges,
            query=" ; ".join(sli.queries),
        )

    def _firing_since(
        self, sli: SliSeries, cfg: SloConfig, windows: list[timedelta], end: int, method: str
    ) -> datetime | None:
        """First minute of the firing streak that is still going at `end` (None when nothing fires now).

        Earlier, unrelated blips (one slow minute at the start of the data) are not this episode.
        """
        since: int | None = None
        for i in range(end, -1, -1):
            if not any(t.fired for t in evaluate_ladder(cfg, {w: sli.stats(i, w, method) for w in windows})):
                break
            since = i
        return None if since is None else sli.good.time_of(since)

    @staticmethod
    def _decision(
        cfg: SloConfig, kind: str, subject: str | None, tiers: list, first: datetime | None, sli: SliSeries
    ) -> dict[str, Any]:
        fired = [t for t in tiers if t.fired]
        page = any(t.action == "page" for t in fired)
        held = [t.tier for t in tiers if "low traffic" in t.note]
        what = kind if not subject else f"{kind} {subject}"
        if fired and kind in SUBSET_KINDS:
            hint, reason = (
                "SEV-2",
                f"{what}: " + tier_reason(fired[0], cfg.long_window_assumption) + " — one subset",
            )
            page = False  # a subset is its own incident, not an edge page (severity policy 3)
        elif fired and page:
            hint, reason = "SEV-1", f"{what}: " + tier_reason(fired[0], cfg.long_window_assumption)
        elif fired:
            hint = "SEV-2"
            reason = (
                f"{what}: " + tier_reason(fired[0], cfg.long_window_assumption) + " — ticket: budget burning"
            )
        elif held:
            hint, reason = (
                None,
                f"{what}: low traffic — review (tier {', '.join(map(str, held))} crossed, not paged)",
            )
        else:
            hint, reason = None, f"{what}: no tier fired"
        return {
            "page": page,
            "fired_tiers": [t.tier for t in fired],
            "severity_hint": hint,
            "reason": reason,
            "subsets": [],
            "low_traffic_tiers": held,
            "firing_since": first.isoformat() if first else None,
            "budgeting": cfg.budgeting,
        }

    def _no_data(
        self,
        run_id: str,
        cfg: SloConfig,
        kind: str,
        subject: str | None,
        as_of: datetime,
        version: int | None,
        sli: SliSeries,
        why: str,
    ) -> IndicatorSnapshot:
        return IndicatorSnapshot(
            run_id=run_id,
            service=cfg.service,
            kind=kind,
            subject=subject,
            as_of=as_of,
            path="counters",
            objective=cfg.objective,
            sli=None,
            error_rate=None,
            totals={"budgeting": cfg.budgeting},
            exclusions=[],
            single_window_burn={"window": None, "burn": None, "events": 0},
            tiers=[],
            assumption={"mode": cfg.long_window_assumption, "note": why},
            budget=None,
            other_path={"path": "counters"},
            decision={
                "page": False,
                "fired_tiers": [],
                "severity_hint": None,
                "reason": f"{why} — never reported as 100%",
                "subsets": [],
            },
            no_data=True,
            config_version=version,
            gaps=sli.gaps + [why],
            query=" ; ".join(sli.queries),
        )


class PathByRunEvaluator:
    """Requests path for Part I replays, counters path for advanced runs (one port, two implementations)."""

    def __init__(
        self, requests: IndicatorEvaluator, counters: CounterPathEvaluator, runs: RunRepository
    ) -> None:
        self.requests = requests
        self.counters = counters
        self.runs = runs

    def evaluate(
        self,
        run_id: str,
        service: str,
        at: datetime | None = None,
        kind: str = "availability",
        subject: str | None = None,
    ) -> IndicatorSnapshot:
        run = self.runs.get(run_id)
        if run is not None and run.kind in COUNTER_KINDS:
            return self.counters.evaluate(run_id, service, at=at, kind=kind, subject=subject)
        return self.requests.evaluate(run_id, service, at=at, kind=kind, subject=subject)
