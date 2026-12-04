"""Observe stage: IndicatorEvaluator — the honest SLI as of the scenario clock (BUILD_PLAN 4.8, Y3 S5).

Only rows with `window_start <= ts <= clock` are seen. Each row gets one bit mask of matching rules;
prefix sums
over time give every ladder window in O(log n), so the detector can evaluate on every tick.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from chabagan.application.ports.analysis import SloConfigSource
from chabagan.application.ports.clock import Clock
from chabagan.application.ports.telemetry import MetricsQuery, RunRepository
from chabagan.domain.shared.errors import NotFound
from chabagan.domain.shared.time import format_duration
from chabagan.domain.slo.burn import (
    WindowStats,
    burn_of,
    error_budget,
    evaluate_ladder,
    tier_reason,
)
from chabagan.domain.slo.config import SloConfig, SloConfigSet
from chabagan.domain.slo.sli import metrics_sli, paths_agree, request_sli
from chabagan.domain.slo.snapshot import IndicatorSnapshot


@dataclass(frozen=True)
class StaticConfig:
    """SloConfigSource over one already-loaded config (tests, and until config versions are stored)."""

    config: SloConfigSet
    version: int | None = None

    def current(self) -> tuple[int | None, SloConfigSet]:
        return self.version, self.config


def _r(x: float | None, digits: int = 6) -> float | None:
    return None if x is None else round(x, digits)


class RequestPathEvaluator:
    """IndicatorEvaluator over the request path, with the metrics path as the second opinion."""

    def __init__(
        self, metrics: MetricsQuery, runs: RunRepository, clock: Clock, config: SloConfigSource
    ) -> None:
        self.metrics = metrics
        self.runs = runs
        self.clock = clock
        self.config = config

    def evaluate(
        self,
        run_id: str,
        service: str,
        at: datetime | None = None,
        kind: str = "availability",
        subject: str | None = None,
    ) -> IndicatorSnapshot:
        version, cfgset = self.config.current()
        cfg = cfgset.for_service(service)
        run = self.runs.get(run_id)
        if run is None:
            raise NotFound("run", run_id)
        as_of = at or self.clock.now(run_id)
        data_start = run.window_start
        windows = sorted({t.long for t in cfg.ladder} | {t.short for t in cfg.ladder})
        longest = windows[-1] if windows else timedelta(0)
        lo = max(data_start, as_of - longest)
        res = self.metrics.requests(run_id, lo, as_of)
        rows = [r for r in res.items if r.service == cfg.service] if as_of >= lo else []
        main = request_sli(rows, cfg.exclusions)

        # per-row flags for the window maths (same rules as `main`)
        enabled = [r for r in cfg.exclusions if r.enabled]
        times = [r.ts for r in rows]
        kept_cum = [0]
        err_cum = [0]
        for r in rows:
            keep = not any(rule.matches(r) for rule in enabled)
            kept_cum.append(kept_cum[-1] + keep)
            err_cum.append(err_cum[-1] + (keep and r.outcome == "error"))

        def stats(window: timedelta) -> WindowStats:
            start = as_of - window
            i = bisect.bisect_left(times, start)
            kept = kept_cum[-1] - kept_cum[i]
            errors = err_cum[-1] - err_cum[i]
            covered = max(timedelta(0), as_of - max(start, data_start))
            return WindowStats(window, kept, errors, min(covered, window))

        by_window = {w: stats(w) for w in windows}
        tiers = evaluate_ladder(cfg, by_window)
        shortest = windows[0] if windows else None
        single = (
            burn_of(by_window[shortest], cfg.allowed_error_rate, cfg.long_window_assumption)
            if shortest
            else None
        )

        other = self._metrics_path(run_id, cfg, lo, as_of, main.error_rate)
        budget = error_budget(cfg, cfgset.requests_per_second, main.errors) if not main.no_data else None
        decision = self._decision(cfg, cfgset, main, tiers)
        data_seconds = max(0.0, (as_of - data_start).total_seconds())
        other_mode = "clean_prior" if cfg.long_window_assumption != "clean_prior" else "sustained"
        alt = {
            format_duration(t.long): _r(
                t.long_clean_prior
                if other_mode == "clean_prior"
                else burn_of(by_window[t.long], cfg.allowed_error_rate, "sustained").burn,
                4,
            )
            for t in tiers
        }
        partial = [w for w, s in by_window.items() if not s.full]
        return IndicatorSnapshot(
            run_id=run_id,
            service=cfg.service,
            kind=kind,
            subject=subject,
            as_of=as_of,
            path="requests",
            objective=cfg.objective,
            sli=_r(main.sli),
            error_rate=_r(main.error_rate),
            totals={
                "seen": main.seen,
                "raw_errors": main.raw_errors,
                "user_visible": main.kept,
                "user_visible_errors": main.errors,
                "removed": main.seen - main.kept,
            },
            exclusions=main.exclusions,
            single_window_burn={
                "window": format_duration(shortest) if shortest else None,
                "burn": _r(single.burn, 4) if single else None,
                "events": single.events if single else 0,
            },
            tiers=tiers,
            assumption={
                "mode": cfg.long_window_assumption,
                "data_minutes": round(data_seconds / 60, 2),
                "alternative": {"mode": other_mode, "long_burns": alt},
                "note": (
                    f"Data covers {round(data_seconds / 60, 2)} min; windows longer than that use "
                    f"'{cfg.long_window_assumption}' (Appendix C / Section 17 item 5)."
                    if partial
                    else "Every window is fully covered by data; no assumption needed."
                ),
            },
            budget=budget,
            other_path=other,
            decision=decision,
            no_data=main.no_data,
            config_version=version,
            gaps=list(res.gaps) + ([] if rows else ["no request observations in the window"]),
            query=res.query,
        )

    def _metrics_path(
        self, run_id: str, cfg: SloConfig, lo: datetime, as_of: datetime, req_rate: float | None
    ) -> dict[str, Any]:
        res = self.metrics.window_metrics(run_id)
        inside = [m for m in res.items if m.window_start >= lo and m.window_end <= as_of]
        source = cfg.measured_at or "gateway-edge"
        msli = metrics_sli(inside, cfg.exclusions, cfg.service, source)
        if msli.no_data:
            return {
                "path": "metrics",
                "sli": None,
                "error_rate": None,
                "agrees": None,
                "note": "no complete metric window up to the clock yet",
                "refs": [],
            }
        sel = f'source="{source}",service="{cfg.service}"'
        return {
            "path": "metrics",
            "sli": _r(msli.sli),
            "error_rate": _r(msli.error_rate),
            "totals": {"user_visible": msli.total, "user_visible_errors": msli.errors},
            "removed": msli.removed,
            "agrees": paths_agree(req_rate, msli.error_rate, cfg.allowed_error_rate),
            "refs": msli.refs,
            "notes": msli.notes,
            "query": f"sum(increase(http_requests_errors_total{{{sel}}}[w]))"
            f' / sum(increase(http_requests_total{{source="{source}",service="{cfg.service}"}}[w]))',
        }

    @staticmethod
    def _decision(cfg: SloConfig, cfgset: SloConfigSet, main: Any, tiers: list) -> dict[str, Any]:
        if main.no_data:
            return {
                "page": False,
                "fired_tiers": [],
                "severity_hint": None,
                "reason": "no data in the window — never reported as 100%",
                "subsets": [],
            }
        fired = [t for t in tiers if t.fired]
        page = any(t.action == "page" for t in fired)
        subsets = []
        min_factor = min((t.factor for t in cfg.ladder), default=1.0)
        for rule in cfg.exclusions:
            s = (getattr(main, "subsets", {}) or {}).get(rule.id)
            kind = "canary" if rule.match.get("is_canary") is True else None
            if not s or not s["rows"] or kind is None or kind not in cfgset.severity_subset_kinds:
                continue
            rate = s["errors"] / s["rows"]
            burn = rate / cfg.allowed_error_rate
            if burn >= min_factor:
                subsets.append(
                    {
                        "kind": kind,
                        "rule_id": rule.id,
                        "rows": s["rows"],
                        "errors": s["errors"],
                        "error_rate": round(rate, 6),
                        "burn": round(burn, 2),
                    }
                )
        if page:
            first = fired[0]
            hint, reason = "SEV-1", tier_reason(first, cfg.long_window_assumption)
        elif fired:
            hint, reason = (
                "SEV-2",
                tier_reason(fired[0], cfg.long_window_assumption) + " — ticket: budget burning",
            )
        elif subsets:
            hint = "SEV-2"
            reason = f"{subsets[0]['kind']} subset failing; edge SLI within objective"
        else:
            hint, reason = None, "users are fine: no tier fired"
        return {
            "page": page,
            "fired_tiers": [t.tier for t in fired],
            "severity_hint": hint,
            "reason": reason,
            "subsets": subsets,
        }
