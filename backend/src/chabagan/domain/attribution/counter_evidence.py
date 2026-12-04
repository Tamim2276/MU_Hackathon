"""Evidence from 72 h of 1-minute counters (R10, Y8): what moved, when it began, and who saw it.

Part II runs have no per-request rows; their evidence is cumulative counters. This module turns them into
what attribution needs:

    samples      one MetricSample per series: its increase over the incident window (a gauge: its peak),
                 so mechanism signals such as `envoy_cluster_upstream_cx_overflow` count as "seen"
    onset        the minute the dominant error series began to move after a quiet spell
    errors       5xx increases by reporter, service and response flag, to test a hypothesis against
                 (UO at reporter=source only = mesh limit; 5xx at both reporters = the application)

Nulls are scrape gaps: a gap is reported, never read as zero.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from chabagan.domain.slo.counters import Minutes
from chabagan.domain.telemetry.models import CounterSeries, MetricSample

REQUESTS = "istio_requests_total"
CALLER_REPORTERS = ("source", "waypoint")  # the caller-side proxy (a waypoint in ambient mode)
QUIET_MINUTES = 30  # a series must be still this long before a movement counts as a fresh start


def is_error(series: CounterSeries) -> bool:
    if series.name == REQUESTS:
        return str(series.labels.get("response_code", "")).startswith("5")
    return series.name.startswith("envoy_cluster_") and (
        series.name.endswith("_overflow") or "ejections" in series.name
    )


def upstream_of(labels: dict[str, str]) -> str | None:
    """`destination_service`, or the service in an Envoy cluster name `outbound|8080||svc.ns.svc...`."""
    if labels.get("destination_service"):
        return labels["destination_service"]
    cluster = labels.get("cluster", "")
    if "||" in cluster:
        return cluster.split("||", 1)[1].split(".", 1)[0] or None
    return None


@dataclass(frozen=True)
class Move:
    ref: str
    series: CounterSeries
    minutes: Minutes

    @property
    def gauge(self) -> bool:
        return self.series.kind == "gauge"

    def amount(self, start: datetime, end: datetime) -> float:
        """Increase over (start, end]; a gauge gives its peak in that span."""
        lo, hi = self.minutes.index_at(start) + 1, self.minutes.index_at(end)
        if hi < lo:
            return 0.0
        if self.gauge:
            return max((v for v in self.minutes.values[lo : hi + 1] if v is not None), default=0.0)
        total, _, _ = self.minutes.window(hi, hi - lo + 1)
        return total

    def fresh_start(self, until: datetime) -> datetime | None:
        """Start of the movement in progress at `until`: the first moving minute after a quiet spell.

        Only a movement still going within QUIET_MINUTES of `until` counts; an old one that stopped is not
        "in progress"."""
        vals = self.minutes.values
        hi = self.minutes.index_at(until)
        moving = [i for i in range(hi + 1) if vals[i]]
        if not moving or hi - moving[-1] > QUIET_MINUTES:
            return None
        start = moving[-1]
        for i in reversed(moving[:-1]):
            if start - i > QUIET_MINUTES:
                break
            start = i
        return self.minutes.time_of(start)  # the first scrape that shows the movement

    def label(self) -> str:
        inner = ", ".join(f'{k}="{v}"' for k, v in sorted(self.series.labels.items()))
        return f"{self.series.name}{{{inner}}}"


class CounterEvidence:
    """Counters of one run, read as of `as_of`, over an incident window of `window` minutes."""

    def __init__(self, series: Sequence[CounterSeries], as_of: datetime, window: int = 60) -> None:
        self.as_of = as_of
        self.window = timedelta(minutes=window)
        self.moves = [Move(f"CTR-{i + 1:04d}", s, Minutes.of_counter(s)) for i, s in enumerate(series)]

    def __bool__(self) -> bool:
        return bool(self.moves)

    @property
    def since(self) -> datetime:
        return self.as_of - self.window

    def samples(self, run_id: str) -> list[MetricSample]:
        """One sample per series over the incident window (the bridge into the evidence linker)."""
        return [
            MetricSample(
                run_id,
                m.ref,
                m.series.name,
                dict(m.series.labels),
                self.since,
                self.as_of,
                m.amount(self.since, self.as_of),
                origin="counters",
            )
            for m in self.moves
        ]

    def dominant(self) -> Move | None:
        """The error series that rose most against the hour before the window (steady noise never wins)."""
        before = self.since - self.window
        scored = []
        for m in self.moves:
            if not is_error(m.series):
                continue
            now, then = m.amount(self.since, self.as_of), m.amount(before, self.since)
            if now > 0 and now > 2 * then:
                scored.append((now / (then + 1.0), now, m.ref, m))
        return max(scored, key=lambda t: t[:3])[3] if scored else None

    def onset(self) -> datetime | None:
        top = self.dominant()
        return top.fresh_start(self.as_of) if top else None

    def errors(
        self,
        service: str,
        reporters: tuple[str, ...],
        start: datetime,
        end: datetime,
        flagged: bool | None = None,
    ) -> float:
        """5xx on calls to `service` reported by `reporters`; `flagged` True = mesh flag set, False = '-'."""
        total = 0.0
        for m in self.moves:
            lab = m.series.labels
            if m.series.name != REQUESTS or not is_error(m.series) or lab.get("reporter") not in reporters:
                continue
            if lab.get("destination_service") != service or "pod" in lab or "route" in lab:
                continue
            flag = lab.get("response_flags", "-")
            if flagged is not None and (flag not in ("", "-")) != flagged:
                continue
            total += m.amount(start, end)
        return total

    def signal(self, name: str, start: datetime, end: datetime) -> float | None:
        """Total of a named series over (start, end]; None when no such series exists (not exported)."""
        found = [m for m in self.moves if m.series.name == name]
        return sum(m.amount(start, end) for m in found) if found else None

    def failing_calls(self) -> list[tuple[str, str, str, str, float]]:
        """(reporter, caller, upstream, flag, increase) for 5xx call series in the incident window."""
        out = []
        for m in self.moves:
            lab = m.series.labels
            if m.series.name != REQUESTS or not is_error(m.series) or "pod" in lab or "route" in lab:
                continue
            amount = m.amount(self.since, self.as_of)
            if amount > 0:
                out.append(
                    (
                        lab.get("reporter", "?"),
                        lab.get("source_workload", ""),
                        lab.get("destination_service", "?"),
                        lab.get("response_flags", "-"),
                        amount,
                    )
                )
        return sorted(out, key=lambda r: -r[4])

    def gaps(self) -> list[tuple[datetime, datetime]]:
        """Scrape gaps across all series, overlapping ranges merged."""
        spans = sorted(
            (m.minutes.time_of(a), m.minutes.time_of(b)) for m in self.moves for a, b in m.minutes.gaps()
        )
        merged: list[tuple[datetime, datetime]] = []
        for a, b in spans:
            if merged and a <= merged[-1][1] + timedelta(minutes=1):
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        return merged


def attribution_counters() -> list[str]:
    """Counter names an attribution reads: requests by reporter, plus every catalogued mechanism signal."""
    from chabagan.domain.attribution.mechanisms import CATALOGUE

    signals = sorted({s for m in CATALOGUE for s in m.signals if s.startswith("envoy_")})
    return [REQUESTS, *signals]
