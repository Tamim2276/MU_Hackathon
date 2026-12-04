"""Mechanism catalogue (BUILD_PLAN 4.9, Y5 S2): which field, moved which way, must produce which signal.

A change is only a cause if the evidence shows the signal its mechanism predicts. This table is general
service-mesh knowledge (Istio / Envoy field names), not knowledge about any scenario.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from chabagan.domain.shared.time import parse_duration

DIRECTIONS = ("down", "up", "changed", "any")


@dataclass(frozen=True)
class Mechanism:
    id: str
    field: str  # normalised field path ("http[].retries.attempts")
    object_kinds: tuple[str, ...]
    direction: str  # the direction that causes harm: one of DIRECTIONS
    signals: tuple[str, ...]  # metric names the evidence must show (any one is enough)
    failure_modes: tuple[str, ...]  # failure modes it explains
    explains: str
    path_level: bool = False  # applies to the request path (gateway / route), not to one upstream object
    requires_protocol: str | None = None
    subset_signal: bool = False  # the signal is errors on one subset (rollout label), not a counter


CATALOGUE: tuple[Mechanism, ...] = (
    Mechanism(
        "pool_connections_lowered",
        "trafficPolicy.connectionPool.tcp.maxConnections",
        ("DestinationRule",),
        "down",
        ("envoy_cluster_upstream_cx_overflow",),
        ("UO",),
        "fewer upstream connections: requests queue (latency first), then overflow with 503 UO "
        "when the pending limit is also low",
    ),
    Mechanism(
        "pending_limit_lowered",
        "trafficPolicy.connectionPool.http.http1MaxPendingRequests",
        ("DestinationRule",),
        "down",
        ("envoy_cluster_upstream_rq_pending_overflow",),
        ("UO",),
        "a short pending queue overflows at once: each overflow is a fast 503 UO",
    ),
    Mechanism(
        "h2_active_limit_lowered",
        "trafficPolicy.connectionPool.http.http2MaxRequests",
        ("DestinationRule",),
        "down",
        ("envoy_cluster_upstream_rq_active_overflow",),
        ("UO",),
        "HTTP/2 multiplexes on few connections; the active-request cap overflows with 503 UO",
        requires_protocol="HTTP/2",
    ),
    Mechanism(
        "outlier_ejection_tightened",
        "trafficPolicy.outlierDetection.consecutive5xxErrors",
        ("DestinationRule",),
        "down",
        ("envoy_cluster_outlier_detection_ejections_active",),
        ("UH",),
        "hosts are ejected sooner: partial ejection adds latency, all hosts ejected gives 503 UH",
    ),
    Mechanism(
        "outlier_ejection_widened",
        "trafficPolicy.outlierDetection.maxEjectionPercent",
        ("DestinationRule",),
        "up",
        ("envoy_cluster_outlier_detection_ejections_active",),
        ("UH",),
        "more hosts may be ejected at once, up to all of them: 503 UH",
    ),
    Mechanism(
        "retries_raised",
        "http[].retries.attempts",
        ("VirtualService",),
        "up",
        ("envoy_cluster_upstream_rq_retry",),
        ("URX",),
        "each failing call is retried: more load on a failing upstream, then retries exhausted (URX)",
        path_level=True,
    ),
    Mechanism(
        "timeout_lowered",
        "http[].timeout",
        ("VirtualService",),
        "down",
        (),
        ("UT",),
        "a shorter deadline: slow calls end as 504 UT",
        path_level=True,
    ),
    Mechanism(
        "limiter_tightened",
        "token_bucket.tokens_per_fill",
        ("EnvoyFilter",),
        "down",
        ("envoy_http_local_rate_limited",),
        ("RL",),
        "the local token bucket refills slower: excess requests are shed with 429 RL",
        path_level=True,
    ),
    Mechanism(
        "limiter_bucket_shrunk",
        "token_bucket.max_tokens",
        ("EnvoyFilter",),
        "down",
        ("envoy_http_local_rate_limited",),
        ("RL",),
        "a smaller token bucket absorbs smaller bursts: excess requests are shed with 429 RL",
        path_level=True,
    ),
    Mechanism(
        "canary_version_changed",
        "subsets[canary].labels.version",
        ("DestinationRule",),
        "changed",
        ("http_requests_errors_total",),
        ("NONE",),
        "the canary subset now runs another version; only requests routed to the canary fail",
        subset_signal=True,
    ),
    Mechanism(
        "upstream_flag_or_config",
        "*",
        ("FeatureFlag", "ConfigMap"),
        "any",
        (),
        ("NONE",),
        "a flag or config change on the upstream itself (no mesh field): genuine errors at both reporters",
    ),
)

# Catalogue mechanism -> the plan catalogue's name (section 4.11), so a plan can be built straight from an
# attribution. Non-change causes map by cause kind; anything not ATTRIBUTED gets no corrective plan.
PLAN_MECHANISM: dict[str, str] = {
    "pool_connections_lowered": "pool_limit_lowered",
    "pending_limit_lowered": "pool_limit_lowered",
    "h2_active_limit_lowered": "pool_limit_lowered",
    "outlier_ejection_tightened": "outlier_settings",
    "outlier_ejection_widened": "outlier_settings",
    "retries_raised": "retries_amplified",
    "timeout_lowered": "retries_amplified",
    "limiter_tightened": "limiter_tightened",
    "limiter_bucket_shrunk": "limiter_tightened",
    "canary_version_changed": "canary_failing",
    "upstream_flag_or_config": "flag_configmap",
}
PLAN_BY_CAUSE: dict[str, str] = {"pod": "pod_crash_loop", "dependency": "dependency_saturation"}
NO_PLAN_MECHANISM = "insufficient_evidence"


def plan_mechanism(decision: str, cause_kind: str, mechanisms: list[str]) -> str:
    """The plan catalogue name for this attribution: only an ATTRIBUTED cause gets a corrective plan."""
    if decision != "ATTRIBUTED":
        return NO_PLAN_MECHANISM
    if cause_kind in PLAN_BY_CAUSE:
        return PLAN_BY_CAUSE[cause_kind]
    names = [PLAN_MECHANISM[m] for m in mechanisms if m in PLAN_MECHANISM]
    return names[0] if names else NO_PLAN_MECHANISM


_INDEX = re.compile(r"\[\d+\]")


def normalise_field(field: str | None) -> str:
    """`http[0].retries.attempts` -> `http[].retries.attempts`; named keys like `subsets[canary]` stay."""
    return _INDEX.sub("[]", (field or "").strip())


def _number(value: str | None) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        pass
    try:
        return parse_duration(text).total_seconds()
    except (ValueError, TypeError, KeyError):
        return None


def direction(previous: str | None, current: str | None) -> str:
    """'down' / 'up' for numbers and durations, 'changed' otherwise, 'same' when nothing changed."""
    if previous == current:
        return "same"
    a, b = _number(previous), _number(current)
    if a is None or b is None:
        return "changed"
    return "down" if b < a else "up" if b > a else "same"


def find(field: str | None, object_kind: str | None) -> Mechanism | None:
    """The catalogue entry for this field on this kind of object (exact field match, no guessing)."""
    norm = normalise_field(field)
    for m in CATALOGUE:
        if object_kind and object_kind not in m.object_kinds:
            continue
        if m.field == norm or m.field == "*":
            return m
    return None


def harmful(mechanism: Mechanism, previous: str | None, current: str | None) -> bool:
    """Did the change move in the direction the mechanism says causes harm?"""
    moved = direction(previous, current)
    if mechanism.direction == "any":  # a patch with its values unrecorded still changed something
        return moved != "same" or (previous is None and current is None)
    if mechanism.direction == "changed":
        return moved in ("changed", "up", "down")
    return moved == mechanism.direction


def invalid_values(
    field: str | None, previous: str | None, current: str | None, rules: dict[str, dict[str, float]]
) -> list[str]:
    """Values outside the configured schema (`value_rules` in config/safety.yaml), for both sides."""
    rule = rules.get(normalise_field(field)) or rules.get(field or "")
    if not rule:
        return []
    short = normalise_field(field).rsplit(".", 1)[-1]
    out = []
    for side, value in (("previous", previous), ("current", current)):
        number = _number(value)
        if number is None:
            continue
        if "min" in rule and number < rule["min"]:
            out.append(f"{side} value {short}={value} is below the minimum {rule['min']:g}")
        if "max" in rule and number > rule["max"]:
            out.append(f"{side} value {short}={value} is above the maximum {rule['max']:g}")
    return out
