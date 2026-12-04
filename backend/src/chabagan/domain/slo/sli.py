"""Honest SLI on the request path and the metrics path (BUILD_PLAN 4.8).

seen       = rows in the window
removed[r] = rows matching enabled rule r (each rule counted on its own; overlaps counted in each)
kept       = rows no enabled rule matches
errors     = kept rows with outcome "error"
sli        = 1 - errors / kept           (kept == 0 -> None: "no data", never 100%)
sli_without[r] = same with rule r disabled and every other rule still enabled
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from chabagan.domain.slo.config import ExclusionRule
from chabagan.domain.telemetry.models import MetricSample


@dataclass(frozen=True)
class ExclusionResult:
    rule_id: str
    enabled: bool
    removed: int
    sli_without: float | None
    error_rate_without: float | None
    description: str = ""


@dataclass(frozen=True)
class RequestSli:
    seen: int
    raw_errors: int
    kept: int
    errors: int
    exclusions: list[ExclusionResult]
    subsets: dict[str, dict[str, int]] = field(default_factory=dict)  # rule -> {"rows", "errors"}

    @property
    def no_data(self) -> bool:
        return self.kept == 0

    @property
    def error_rate(self) -> float | None:
        return None if self.kept == 0 else self.errors / self.kept

    @property
    def sli(self) -> float | None:
        rate = self.error_rate
        return None if rate is None else 1.0 - rate


def _rate(errors: int, total: int) -> float | None:
    return None if total == 0 else errors / total


def request_sli(rows: Iterable[Any], rules: Sequence[ExclusionRule]) -> RequestSli:
    """One pass: every row gets a bit mask of the enabled rules it matches."""
    enabled = [r for r in rules if r.enabled]
    bits = {r.id: 1 << i for i, r in enumerate(enabled)}
    tally: Counter[tuple[int, bool]] = Counter()
    for row in rows:
        mask = 0
        for r in enabled:
            if r.matches(row):
                mask |= bits[r.id]
        tally[(mask, row.outcome == "error")] += 1

    def count(pred) -> tuple[int, int]:
        total = sum(n for (m, _), n in tally.items() if pred(m))
        errs = sum(n for (m, failed), n in tally.items() if failed and pred(m))
        return total, errs

    seen, raw_errors = count(lambda m: True)
    kept, errors = count(lambda m: m == 0)
    results: list[ExclusionResult] = []
    subsets: dict[str, dict[str, int]] = {}
    for rule in rules:
        if not rule.enabled:
            rate = _rate(errors, kept)
            results.append(
                ExclusionResult(rule.id, False, 0, None if rate is None else 1 - rate, rate, rule.describe())
            )
            continue
        b = bits[rule.id]
        removed, removed_errors = count(lambda m, b=b: bool(m & b))
        k, e = count(lambda m, b=b: m & ~b == 0)
        rate = _rate(e, k)
        results.append(
            ExclusionResult(rule.id, True, removed, None if rate is None else 1 - rate, rate, rule.describe())
        )
        subsets[rule.id] = {"rows": removed, "errors": removed_errors}
    return RequestSli(seen, raw_errors, kept, errors, results, subsets)


# ---------------------------------------------------------------- metrics path


@dataclass(frozen=True)
class MetricsSli:
    total: float
    errors: float
    removed: dict[str, float]
    refs: list[str]
    notes: list[str]

    @property
    def no_data(self) -> bool:
        return self.total <= 0

    @property
    def error_rate(self) -> float | None:
        return None if self.total <= 0 else self.errors / self.total

    @property
    def sli(self) -> float | None:
        rate = self.error_rate
        return None if rate is None else 1.0 - rate


EDGE_TOTAL = "http_requests_total"
EDGE_ERRORS = "http_requests_errors_total"


def _edge(samples: Iterable[MetricSample], name: str, service: str, source: str) -> list[MetricSample]:
    return [
        s
        for s in samples
        if s.name == name and s.labels.get("source") == source and s.labels.get("service", service) == service
    ]


def _plain(samples: list[MetricSample], *extra: str) -> list[MetricSample]:
    """Series whose labels are only service/source (+ the extra keys given)."""
    allowed = {"service", "source", *extra}
    return [s for s in samples if set(s.labels) <= allowed]


def metrics_sli(
    samples: Iterable[MetricSample],
    rules: Sequence[ExclusionRule],
    service: str,
    source: str = "gateway-edge",
) -> MetricsSli:
    """Second, independent path from edge window metrics.

    The edge already counts each user request once (retries live in upstream_rq_retry),
    so the retry rule needs
    no subtraction here. Canary is removed via `rollout="canary"`, rate-limited requests via `status="429"`.
    """
    samples = list(samples)
    totals = _edge(samples, EDGE_TOTAL, service, source)
    errors = _edge(samples, EDGE_ERRORS, service, source)
    notes: list[str] = []
    refs: list[str] = []
    enabled = {r.id: r for r in rules if r.enabled}

    plain_total = _plain(totals)
    if plain_total:
        total = sum(s.value for s in plain_total)
        refs += [s.ref for s in plain_total]
    else:
        split = [s for s in totals if "rollout" in s.labels]
        total = sum(s.value for s in split)
        refs += [s.ref for s in split]
    plain_err = _plain(errors)
    if plain_err:
        err = sum(s.value for s in plain_err)
        refs += [s.ref for s in plain_err]
    else:
        by_status = [s for s in errors if "status" in s.labels and "rollout" not in s.labels]
        by_rollout = [s for s in errors if "rollout" in s.labels and "status" not in s.labels]
        chosen = by_status or by_rollout
        err = sum(s.value for s in chosen)
        refs += [s.ref for s in chosen]

    removed: dict[str, float] = {}
    canary_rule = next((r for r in enabled.values() if r.match.get("is_canary") is True), None)
    if canary_rule is not None:
        c_total = sum(s.value for s in totals if s.labels.get("rollout") == "canary")
        c_err = sum(s.value for s in errors if s.labels.get("rollout") == "canary")
        if c_total or c_err:
            total -= c_total
            err -= c_err
            removed[canary_rule.id] = c_total
            refs += [s.ref for s in totals + errors if s.labels.get("rollout") == "canary"]
    shed_rule = next((r for r in enabled.values() if r.match.get("mesh_rejected") is True), None)
    if shed_rule is not None:
        shed = sum(s.value for s in errors if s.labels.get("status") == "429" and "rollout" not in s.labels)
        if shed:
            total -= shed
            err -= shed
            removed[shed_rule.id] = shed
    retry_rule = next((r for r in enabled.values() if "attempt_number_gt" in r.match), None)
    if retry_rule is not None:
        removed[retry_rule.id] = 0.0
        notes.append("edge metrics count each user request once; retries are not in these series")
    return MetricsSli(max(total, 0.0), max(err, 0.0), removed, sorted(set(refs)), notes)


def paths_agree(a: float | None, b: float | None, allowed_error_rate: float) -> bool | None:
    """Both error rates within a tenth of the error budget rate (or 1% relative) of each other."""
    if a is None or b is None:
        return None
    return abs(a - b) <= max(0.1 * allowed_error_rate, 0.01 * max(a, b))
