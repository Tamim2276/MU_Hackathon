"""Failure-mode classifier (BUILD_PLAN 4.9 table, Y5 S1): HTTP code x Envoy flag x reporter -> what failed.

Only structured fields are read here (status code, `response_flags`, span kind / log reporter). Free log
text is untrusted and goes through `GuardedReasoning.classify_logs` in the use case (S5); its hints can be
passed in, but a structured flag always wins and a disagreement is recorded, never hidden.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from chabagan.domain.telemetry.models import LogLine, Span
from chabagan.domain.telemetry.objects import service_from_cluster

MODES = ("UO", "UH", "UT", "URX", "UC", "RL", "NONE", "UNKNOWN")
MESH_FLAGS = ("UO", "UH", "UT", "URX", "UC", "RL")
REPORTERS = ("source", "destination", "unknown")


@dataclass(frozen=True)
class ModeInfo:
    meaning: str
    usual_cause: str
    statuses: tuple[int, ...]
    reporters: tuple[str, ...]  # where this flag is normally seen
    restart_helps: str  # "no" | "sometimes" | "unknown"


CATALOGUE: dict[str, ModeInfo] = {
    "UO": ModeInfo(
        "caller-side limit hit: connection pool, pending queue or HTTP/2 active requests",
        "DestinationRule connectionPool lowered",
        (503,),
        ("source",),
        "no",
    ),
    "UH": ModeInfo(
        "no healthy upstream: all hosts ejected or down",
        "outlierDetection change or upstream down",
        (503,),
        ("source",),
        "no",
    ),
    "UT": ModeInfo("deadline exceeded", "VirtualService timeout", (504,), ("source",), "no"),
    "URX": ModeInfo("retries exhausted", "retry policy plus a failing upstream", (503,), ("source",), "no"),
    "UC": ModeInfo(
        "upstream connection terminated",
        "crashing pod or connection resets",
        (503,),
        ("source", "destination"),
        "sometimes",
    ),
    "RL": ModeInfo(
        "local rate limiter shed the request",
        "EnvoyFilter token bucket lowered",
        (429,),
        ("destination",),
        "no",
    ),
    "NONE": ModeInfo(
        "the upstream application returned the error itself",
        "app bug, feature flag or dependency saturation",
        (500, 502, 503),
        ("source", "destination"),
        "no",
    ),
    "UNKNOWN": ModeInfo("failure without enough signal to classify", "unknown", (), (), "unknown"),
}


@dataclass(frozen=True)
class FailureMode:
    """BUILD_PLAN 4.5 `FailureMode`."""

    code: str
    http_status: int | None
    reporter: str
    meaning: str


@dataclass(frozen=True)
class FailureObservation:
    """One failed (or successful) call as one piece of evidence says it happened."""

    ref: str
    kind: str  # "span" | "log"
    service: str | None  # who reported it
    upstream: str | None  # who it called (source side), None on the destination side
    http_status: int | None
    flag: str | None  # Envoy response flag; None when the evidence has none
    reporter: str  # "source" | "destination" | "unknown"
    trace_id: str | None = None
    pod: str | None = None
    subset: str | None = None

    @property
    def failed(self) -> bool:
        return self.http_status is not None and self.http_status >= 400

    @property
    def mesh_flag(self) -> str | None:
        return self.flag if self.flag in MESH_FLAGS else None


@dataclass(frozen=True)
class FailureSignature:
    """What the evidence as a whole says failed (step 1 of the attribution algorithm)."""

    mode: FailureMode
    basis: str  # "flags" | "both_reporters" | "text_hint" | "none"
    by_mode: dict[str, int]
    supporting: list[str]  # evidence refs that carry the chosen mode
    propagated: list[str]  # failed calls with no flag that are explained by the chosen mode
    upstreams: list[str]
    failing_services: list[str]  # services whose own server side produced the failure
    pods: list[str]
    subsets: list[str]
    disagreements: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def restart_helps(self) -> str:
        return CATALOGUE[self.mode.code].restart_helps


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _flag(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def classify(http_status: int | None, flag: str | None, reporter: str = "unknown") -> FailureMode:
    """One call: code x flag x reporter -> failure mode. A success is never a failure mode."""
    flag = _flag(flag)
    if http_status is not None and http_status < 400:
        code = "UNKNOWN"
    elif flag in MESH_FLAGS:
        code = flag
    elif http_status is not None and http_status >= 500 and reporter == "destination":
        code = "NONE"  # the upstream itself answered with the error
    else:
        code = "UNKNOWN"  # 429 without RL, 5xx with no flag seen only at the caller, or no status
    return FailureMode(code, http_status, reporter, CATALOGUE[code].meaning)


def from_span(span: Span) -> FailureObservation:
    a = span.attributes
    client = span.kind == "CLIENT"
    status = _int(a.get("http.response.status_code"))
    upstream = (
        (a.get("server.address") or service_from_cluster(a.get("upstream_cluster"))) if client else None
    )
    return FailureObservation(
        ref=span.ref,
        kind="span",
        service=span.service,
        upstream=upstream,
        http_status=status,
        flag=_flag(a.get("response_flags")),
        reporter="source" if client else ("destination" if span.kind == "SERVER" else "unknown"),
        trace_id=span.trace_id,
        pod=a.get("k8s.pod.name"),
        subset=a.get("subset") or a.get("rollout"),
    )


def from_log(line: LogLine) -> FailureObservation:
    a = line.attributes
    upstream = service_from_cluster(line.upstream_cluster) or a.get("upstream")
    reporter = line.reporter if line.reporter in REPORTERS else ("source" if upstream else "unknown")
    status = _int(a.get("code")) or _int(a.get("status"))  # pod events carry neither: not a request outcome
    return FailureObservation(
        ref=line.ref,
        kind="log",
        service=line.service,
        upstream=upstream if reporter == "source" else None,
        http_status=status,
        flag=_flag(line.response_flags),
        reporter=reporter,
        trace_id=line.trace_id,
        pod=a.get("pod"),
        subset=a.get("subset"),
    )


def _sorted(values: Iterable[str | None]) -> list[str]:
    return sorted({v for v in values if v})


def failure_signature(
    observations: Iterable[FailureObservation], text_hints: Mapping[str, str] | None = None
) -> FailureSignature:
    """Many calls -> one signature. Flags win; text hints only fill in where no flag exists."""
    obs = list(observations)
    hints = dict(text_hints or {})
    failed = [o for o in obs if o.failed or o.mesh_flag]
    notes: list[str] = []
    disagreements = [
        f"{o.ref}: flag {o.mesh_flag} but log text suggests {hints[o.ref]}"
        for o in failed
        if o.mesh_flag and hints.get(o.ref) not in (None, "UNKNOWN", o.mesh_flag)
    ]

    flagged = Counter(o.mesh_flag for o in failed if o.mesh_flag)
    if flagged:
        code = sorted(flagged.items(), key=lambda kv: (-kv[1], MESH_FLAGS.index(kv[0])))[0][0]
        basis = "flags"
        if len(flagged) > 1:
            notes.append(
                "more than one flag seen: " + ", ".join(f"{k}={v}" for k, v in sorted(flagged.items()))
            )
    else:
        code, basis = _without_flags(failed, hints)

    if basis == "both_reporters":  # keep both sides of the same call: caller saw it, callee produced it
        both = _both_sides(failed)
        chosen = [
            o
            for o in failed
            if (o.reporter == "source" and o.upstream in both)
            or (o.reporter == "destination" and o.service in both)
        ]
    else:
        chosen = [
            o for o in failed if o.mesh_flag == code or (basis != "flags" and classify_one(o, hints) == code)
        ]
    status = Counter(o.http_status for o in chosen if o.http_status).most_common(1)
    reporters = Counter(o.reporter for o in chosen).most_common(1)
    reporter = reporters[0][0] if reporters else "unknown"
    info = CATALOGUE[code]
    if code in MESH_FLAGS and reporter not in info.reporters and reporter != "unknown":
        notes.append(f"{code} usually seen at the {'/'.join(info.reporters)}, here at the {reporter}")
    chosen_refs = {o.ref for o in chosen}
    propagated = [o.ref for o in failed if o.ref not in chosen_refs and not o.mesh_flag]
    by_mode = Counter(o.mesh_flag or "no_flag" for o in failed)
    return FailureSignature(
        mode=FailureMode(code, status[0][0] if status else None, reporter, info.meaning),
        basis=basis if failed else "none",
        by_mode=dict(sorted(by_mode.items())),
        supporting=sorted(chosen_refs),
        propagated=sorted(propagated),
        upstreams=_sorted(o.upstream for o in chosen),
        failing_services=_sorted(o.service for o in chosen if o.reporter == "destination"),
        pods=_sorted(o.pod for o in failed),
        subsets=_sorted(o.subset for o in failed),
        disagreements=disagreements,
        notes=notes if failed else ["no failed call in the evidence"],
    )


def classify_one(o: FailureObservation, hints: Mapping[str, str] | None = None) -> str:
    mode = classify(o.http_status, o.flag, o.reporter).code
    if mode == "UNKNOWN" and hints and hints.get(o.ref) in MODES:
        return hints[o.ref]
    return mode


def _without_flags(failed: list[FailureObservation], hints: Mapping[str, str]) -> tuple[str, str]:
    """No mesh flag anywhere: genuine upstream error only when the destination side also failed."""
    if _both_sides(failed):
        return "NONE", "both_reporters"
    hinted = Counter(hints[o.ref] for o in failed if hints.get(o.ref) in MESH_FLAGS)
    if hinted:
        return hinted.most_common(1)[0][0], "text_hint"
    return "UNKNOWN", "none"


def _both_sides(failed: list[FailureObservation]) -> set[str]:
    """Upstreams whose failure the caller saw and the upstream itself reported (exact name match)."""
    upstreams = {o.upstream for o in failed if o.reporter == "source" and o.upstream}
    dest_failed = {o.service for o in failed if o.reporter == "destination" and (o.http_status or 0) >= 500}
    return {s for s in upstreams & dest_failed if s}
