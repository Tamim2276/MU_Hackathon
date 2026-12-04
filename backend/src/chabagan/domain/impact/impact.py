"""Impact (BUILD_PLAN 4.10, Y6 S1-S2): blast radius, internal vs user-visible, amplification (both readings).

Radius lists only what measurably failed: services on the edge path with failing requests, failing routes,
the named pods, merchants and callers. It is never widened by namespace, team or reverse dependency.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from chabagan.domain.telemetry.models import MetricSample, RequestObservation

RQ_TOTAL = "envoy_cluster_upstream_rq_total"
RQ_RETRY = "envoy_cluster_upstream_rq_retry"


@dataclass(frozen=True)
class BlastRadius:
    services: list[str]
    routes: list[str]
    pods: list[str]
    merchants: list[str]
    callers: list[str]
    off_edge: list[str] = field(
        default_factory=list
    )  # failing services users never reach (reported, not counted)


@dataclass(frozen=True)
class Amplification:
    rq_total: float | None  # attempts (counter, or rows when the counter is missing)
    rq_retry: float | None  # retried attempts
    part1_factor: float | None  # internal failure rate / user-visible failure rate (per user request)
    failed_attempt_rate: float | None  # failed attempts / all attempts
    attempts_per_failed_request: float | None
    load_amplification: float | None  # attempts / user requests
    method: str


@dataclass(frozen=True)
class Impact:
    user_visible_requests: int
    user_visible_errors: int
    user_visible_rate: float | None
    internal_rate: float | None  # failed attempts / user requests (the Part I reading)
    attempts: int
    failed_attempts: int
    amplification: Amplification
    radius: BlastRadius
    counters: list[str] = field(default_factory=list)  # refs of the counters used
    excluded: dict[str, int] = field(default_factory=dict)  # rows left out by SLI rule id (canary, shed)


def blast_radius(
    rows: Iterable[RequestObservation],
    *,
    edge_services: Iterable[str],
    pods: Iterable[str] = (),
    callers: Iterable[str] = (),
) -> BlastRadius:
    """Only what failed: failing services split by edge membership, failing routes by count."""
    failed = [r for r in rows if r.failed]
    edge = set(edge_services)
    by_service = Counter(r.service for r in failed)
    routes = Counter(r.route for r in failed if r.service in edge)
    merchants = sorted({str(getattr(r, "merchant", "")) for r in failed if getattr(r, "merchant", None)})
    return BlastRadius(
        services=sorted(s for s in by_service if s in edge),
        routes=[route for route, _ in sorted(routes.items(), key=lambda kv: (-kv[1], kv[0]))],
        pods=sorted(set(pods)),
        merchants=merchants,
        callers=sorted(set(callers)),
        off_edge=sorted(s for s in by_service if s not in edge),
    )


def _sum(
    metrics: Sequence[MetricSample], name: str, upstream_cluster_of: str | None
) -> tuple[float | None, list]:
    picked = [
        m
        for m in metrics
        if m.name == name
        and (upstream_cluster_of is None or upstream_cluster_of in (m.labels.get("cluster") or ""))
    ]
    if not picked:
        return None, []
    return sum(m.value for m in picked), [m.ref for m in picked]


def _r(x: float | None, digits: int = 4) -> float | None:
    return None if x is None else round(x, digits)


def assess(
    rows: Sequence[RequestObservation],
    metrics: Sequence[MetricSample],
    *,
    service: str,
    radius: BlastRadius,
    upstream: str | None = None,
    exclusions: Sequence[Any] = (),
) -> Impact:
    """User-visible = one row per user request (attempt 1); internal = every attempt, retries included.

    `exclusions`: the service's SLI exclusion rules (`.id`, `.enabled`, `.match`, `.matches(row)`). Rows they
    remove (canary, mesh-shed) are left out of both rates and counted in `excluded`; the retry rule is not
    applied here, because retried attempts are exactly what the internal reading counts.
    """
    rules = [x for x in exclusions if x.enabled and "attempt_number_gt" not in x.match]
    excluded: Counter[str] = Counter()
    mine = []
    for r in rows:
        if r.service != service:
            continue
        hit = next((x.id for x in rules if x.matches(r)), None)
        if hit:
            excluded[hit] += 1
        else:
            mine.append(r)
    users = [r for r in mine if r.attempt_number <= 1]
    failed_attempts = sum(1 for r in mine if r.failed)
    attempts_rows = len(mine)
    # a user request failed when its attempts all failed; rows carry no request id, so count the users whose
    # first attempt failed and was not saved by a successful retry (retries that succeeded are subtracted)
    retry_success = sum(1 for r in mine if r.attempt_number > 1 and not r.failed)
    user_errors = max(0, sum(1 for r in users if r.failed) - retry_success)
    n_users = len(users)

    rq_total, total_refs = _sum(metrics, RQ_TOTAL, upstream)
    rq_retry, retry_refs = _sum(metrics, RQ_RETRY, upstream)
    attempts = int(rq_total) if rq_total is not None else attempts_rows
    if rq_total is not None and rq_retry is not None:
        method = f"counters: attempts = {RQ_TOTAL} ({rq_total:g}), retries = {RQ_RETRY} ({rq_retry:g})"
    elif attempts_rows > n_users:
        method = "request rows: attempts counted by attempt_number (retry counters not in the telemetry)"
    else:
        method = "no retries configured" if attempts_rows == n_users else "request rows"
    user_rate = user_errors / n_users if n_users else None
    internal = failed_attempts / n_users if n_users else None
    amp = Amplification(
        rq_total=rq_total if rq_total is not None else float(attempts_rows),
        rq_retry=rq_retry if rq_retry is not None else float(attempts_rows - n_users),
        part1_factor=_r(internal / user_rate, 2) if internal is not None and user_rate else None,
        failed_attempt_rate=_r(failed_attempts / attempts) if attempts else None,
        attempts_per_failed_request=_r(failed_attempts / user_errors, 2) if user_errors else None,
        load_amplification=_r(attempts / n_users, 2) if n_users else None,
        method=method,
    )
    return Impact(
        user_visible_requests=n_users,
        user_visible_errors=user_errors,
        user_visible_rate=_r(user_rate, 6),
        internal_rate=_r(internal, 6),
        attempts=attempts,
        failed_attempts=failed_attempts,
        amplification=amp,
        radius=radius,
        counters=total_refs + retry_refs,
        excluded=dict(excluded),
    )


def pods_of(attribution: Mapping[str, object] | None) -> list[str]:
    """The pod named by an attribution whose cause is one pod (scenario E)."""
    if not attribution or attribution.get("cause_kind") != "pod":
        return []
    name = attribution.get("object_name")
    return [str(name)] if name else []
