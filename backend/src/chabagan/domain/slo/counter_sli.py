"""SLIs over 72 h of counters (BUILD_PLAN 4.8, R8): availability, latency, per-merchant, per-route.

Availability (user view of a service):
    good = increase(istio_requests_total{reporter="destination", destination_service=S, code not 5xx})
    bad  = increase(…{reporter="destination", destination_service=S, code=~"5.."})
         + increase(istio_requests_total{reporter=~"source|waypoint", source_workload=S, code=~"5.."})
    aggregate series only. The destination side of an upstream counts the same requests as the source side,
    so only the caller's source side is read; other callers at a shared waypoint are not S's users.
Latency (timeslices): per minute slow_share = 1 - Δbucket(le=threshold) / Δbucket(le=+Inf); bad minute when
    slow_share > bad_minute_share.
Per-merchant: payments_requests_total{merchant=M}: error / (error + success).
Per-route: istio_requests_total{reporter="destination", destination_service=S, route=R}.

Occurrences count bad requests; timeslices count bad minutes (a minute is bad when its error share exceeds
the threshold). Both are always computed; config `budgeting_method` says which one drives the decision.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from chabagan.domain.slo.burn import WindowStats
from chabagan.domain.slo.counters import CounterLike, Minutes, is_breakdown, matches

REQUESTS = "istio_requests_total"
LATENCY_BUCKET = "istio_request_duration_milliseconds_bucket"
MERCHANT_REQUESTS = "payments_requests_total"
DESTINATION = "destination"
CALLER_REPORTERS = ("source", "waypoint")


@dataclass
class SliSeries:
    kind: str  # availability | latency | merchant | route
    subject: str | None
    good: Minutes
    bad: Minutes
    bad_minute_share: float  # timeslices: a minute is bad above this share
    queries: list[str]
    series_used: int
    gaps: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        flags: list[float | None] = []
        for g, b in zip(self.good.values, self.bad.values, strict=False):
            if g is None or b is None:
                flags.append(None)
            else:
                total = g + b
                flags.append(1.0 if total > 0 and b / total > self.bad_minute_share else 0.0)
        self.bad_minutes = Minutes(self.good.start, self.good.step, flags)

    @property
    def empty(self) -> bool:
        return self.series_used == 0

    def stats(self, end: int, window: timedelta, method: str) -> WindowStats:
        minutes = max(1, int(window / self.good.step))
        g, g_ok, _ = self.good.window(end, minutes)
        b, b_ok, _ = self.bad.window(end, minutes)
        with_data = min(g_ok, b_ok)
        covered = with_data * self.good.step
        if method == "timeslices":
            bad, _, _ = self.bad_minutes.window(end, minutes)
            return WindowStats(window, with_data, round(bad), covered, requests=round(g + b))
        return WindowStats(window, round(g + b), round(b), covered)


def _select(
    series: Sequence[CounterLike], name: str, want: dict[str, str | tuple[str, ...]], aggregate: bool = True
) -> list[CounterLike]:
    return [
        s
        for s in series
        if s.name == name and matches(s.labels, want) and (not aggregate or not is_breakdown(s.labels))
    ]


def _sum(parts: Sequence[CounterLike], start: datetime, step: timedelta, length: int) -> Minutes:
    return Minutes.total([Minutes.of_counter(s) for s in parts], start, step, length)


def _frame(series: Sequence[CounterLike]) -> tuple[datetime, timedelta, int]:
    first = series[0]
    return first.start, timedelta(seconds=first.step_seconds), max(len(s.values) for s in series)


def _not_5xx(labels: dict[str, str]) -> bool:
    code = labels.get("response_code", "")
    return not (len(code) == 3 and code.startswith("5"))


def _gap_notes(parts: Sequence[CounterLike]) -> list[str]:
    out = []
    for s in parts:
        missing = sum(1 for v in s.values if v is None)
        if missing:
            labels = ",".join(f'{k}="{v}"' for k, v in sorted(s.labels.items()))
            out.append(f"{s.name}{{{labels}}}: {missing} missing point(s)")
    return out


def availability(series: Sequence[CounterLike], service: str, allowed_error_rate: float) -> SliSeries:
    if not series:
        return _empty("availability", None, allowed_error_rate)
    start, step, n = _frame(series)
    dest = _select(series, REQUESTS, {"reporter": DESTINATION, "destination_service": service})
    good = [s for s in dest if _not_5xx(s.labels)]
    bad = [s for s in dest if not _not_5xx(s.labels)]
    bad += _select(
        series, REQUESTS, {"reporter": CALLER_REPORTERS, "source_workload": service, "response_code": "5xx"}
    )
    dest_sel = f'reporter="destination",destination_service="{service}"'
    caller_sel = f'reporter=~"source|waypoint",source_workload="{service}"'
    q_good = f'sum(increase({REQUESTS}{{{dest_sel},response_code!~"5.."}}[w]))'
    q_bad = (
        f'sum(increase({REQUESTS}{{{dest_sel},response_code=~"5.."}}[w]))'
        f' + sum(increase({REQUESTS}{{{caller_sel},response_code=~"5.."}}[w]))'
    )
    return SliSeries(
        "availability",
        None,
        _sum(good, start, step, n),
        _sum(bad, start, step, n),
        allowed_error_rate,
        [q_good, q_bad],
        len(good) + len(bad),
        _gap_notes(good + bad),
    )


def latency(
    series: Sequence[CounterLike], service: str, route: str, threshold_ms: int, bad_minute_share: float
) -> SliSeries:
    want = {"reporter": DESTINATION, "destination_service": service, "route": route}
    buckets = _select(series, LATENCY_BUCKET, want, aggregate=False)
    fast = [s for s in buckets if s.labels.get("le") == str(threshold_ms)]
    every = [s for s in buckets if s.labels.get("le") == "+Inf"]
    if not fast or not every:
        return _empty("latency", route, bad_minute_share)
    start, step, n = _frame(buckets)
    f = _sum(fast, start, step, n)
    a = _sum(every, start, step, n)
    slow: list[float | None] = [
        None if x is None or y is None else max(0.0, y - x) for x, y in zip(f.values, a.values, strict=False)
    ]
    good: list[float | None] = [
        None if x is None or y is None else min(x, y) for x, y in zip(f.values, a.values, strict=False)
    ]
    sel = f'reporter="destination",destination_service="{service}",route="{route}"'
    return SliSeries(
        "latency",
        route,
        Minutes(start, step, good),
        Minutes(start, step, slow),
        bad_minute_share,
        [
            f'1 - sum(increase({LATENCY_BUCKET}{{{sel},le="{threshold_ms}"}}[1m]))'
            f' / sum(increase({LATENCY_BUCKET}{{{sel},le="+Inf"}}[1m])) > {bad_minute_share:g}'
        ],
        len(fast) + len(every),
        _gap_notes(fast + every),
    )


def merchant(series: Sequence[CounterLike], name: str, allowed_error_rate: float) -> SliSeries:
    rows = _select(series, MERCHANT_REQUESTS, {"merchant": name}, aggregate=False)
    if not rows:
        return _empty("merchant", name, allowed_error_rate)
    start, step, n = _frame(rows)
    good = [s for s in rows if s.labels.get("outcome") != "error"]
    bad = [s for s in rows if s.labels.get("outcome") == "error"]
    sel = f'merchant="{name}"'
    return SliSeries(
        "merchant",
        name,
        _sum(good, start, step, n),
        _sum(bad, start, step, n),
        allowed_error_rate,
        [
            f'sum(increase({MERCHANT_REQUESTS}{{{sel},outcome="error"}}[w]))'
            f" / sum(increase({MERCHANT_REQUESTS}{{{sel}}}[w]))"
        ],
        len(rows),
        _gap_notes(rows),
    )


def route(series: Sequence[CounterLike], service: str, name: str, allowed_error_rate: float) -> SliSeries:
    want = {"reporter": DESTINATION, "destination_service": service, "route": name}
    rows = _select(series, REQUESTS, want, aggregate=False)
    if not rows:
        return _empty("route", name, allowed_error_rate)
    start, step, n = _frame(rows)
    good = [s for s in rows if _not_5xx(s.labels)]
    bad = [s for s in rows if not _not_5xx(s.labels)]
    sel = f'reporter="destination",destination_service="{service}",route="{name}"'
    return SliSeries(
        "route",
        name,
        _sum(good, start, step, n),
        _sum(bad, start, step, n),
        allowed_error_rate,
        [
            f'sum(increase({REQUESTS}{{{sel},response_code=~"5.."}}[w]))'
            f" / sum(increase({REQUESTS}{{{sel}}}[w]))"
        ],
        len(rows),
        _gap_notes(rows),
    )


def merchants(series: Sequence[CounterLike]) -> list[str]:
    return sorted(
        {s.labels["merchant"] for s in series if s.name == MERCHANT_REQUESTS and "merchant" in s.labels}
    )


def routes(series: Sequence[CounterLike], service: str) -> list[str]:
    return sorted(
        {
            s.labels["route"]
            for s in series
            if s.name == REQUESTS
            and s.labels.get("destination_service") == service
            and s.labels.get("reporter") == DESTINATION
            and "route" in s.labels
        }
    )


def _empty(kind: str, subject: str | None, share: float) -> SliSeries:
    z = Minutes(datetime.min, timedelta(minutes=1), [])
    return SliSeries(kind, subject, z, z, share, [], 0, [f"no {kind} series in the data"])
