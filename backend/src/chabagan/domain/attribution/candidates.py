"""Candidate generation (BUILD_PLAN 4.9 steps 2-3, Y5 S2): search every change source, keep exact matches.

Each change gets exactly one outcome: a `Candidate` (with how it matched and what its mechanism predicts) or
an `Excluded` entry with the reason. Matching is exact on normalised names; `fx-rates-service` never matches
`fx-rates-cache`. Ranking, timing and evidence are S3/S4; this step only decides who is in the running.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from chabagan.domain.attribution.failure_modes import FailureSignature
from chabagan.domain.attribution.mechanisms import (
    Mechanism,
    direction,
    find,
    harmful,
    invalid_values,
    normalise_field,
)
from chabagan.domain.telemetry.models import CHANGE_SOURCES, ChangeEvent

MATCH_KINDS = ("exact_object", "subset_object", "service_field", "service_owned", "path_by_mechanism")
APP_CONFIG_KINDS = ("FeatureFlag", "ConfigMap")
READ_ONLY_VERBS = ("get", "list", "watch")


@dataclass(frozen=True)
class Candidate:
    change_ref: str
    source: str
    object: str  # "Kind/name"
    field: str  # normalised
    previous: str | None
    current: str | None
    direction: str
    match: str  # one of MATCH_KINDS
    matched_to: str  # the affected service / subset / failure mode it matched
    mechanism: str | None  # Mechanism.id, None when the field is not in the catalogue
    expected_signals: tuple[str, ...]
    explains_modes: tuple[str, ...]
    mode_consistent: bool  # the mechanism explains the observed failure mode
    harmful_direction: bool  # moved the way the mechanism says causes harm
    effective_at: datetime
    times: dict[str, datetime | None]
    author: str | None
    author_kind: str | None
    sha: str | None
    message: str | None
    is_emergency: bool
    invalid_values: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Excluded:
    change_ref: str
    object: str
    reason: str


@dataclass(frozen=True)
class CandidateSearch:
    candidates: list[Candidate]
    excluded: list[Excluded]
    sources_searched: list[str]  # every source, with how many events it held ("git: 3", "gitops: 0")
    affected: list[str]
    window: tuple[datetime | None, datetime | None]


def _affected(sig: FailureSignature) -> list[str]:
    return sorted(set(sig.upstreams) | set(sig.failing_services))


def _match(
    change: ChangeEvent, mech: Mechanism | None, sig: FailureSignature, affected: list[str]
) -> tuple[str, str] | None:
    name = change.object_name or ""
    if name in affected:
        return "exact_object", name
    for svc in affected:  # the upstream's own subset object: "<service>-<subset>" for a subset seen failing
        for subset in sig.subsets:
            if name == f"{svc}-{subset}" and f"[{subset}]" in (change.field or ""):
                return "subset_object", f"{svc} subset {subset}"
    service = change.raw.get("service") if isinstance(change.raw, dict) else None
    if service and service in affected:
        return "service_field", str(service)
    if (
        change.object_kind in APP_CONFIG_KINDS
    ):  # the upstream's own flag or config: `ledger.x` -> ledger-service
        for svc in affected:
            if re.match(rf"^{re.escape(service_base(svc))}[.\-_]", name):
                return "service_owned", svc
    if mech and mech.path_level and sig.mode.code in mech.failure_modes:
        return "path_by_mechanism", f"{sig.mode.code} on the request path"
    return None


def service_base(service: str) -> str:
    for suffix in ("-service", "-svc"):
        if service.endswith(suffix):
            return service[: -len(suffix)]
    return service


def _unusable(c: ChangeEvent) -> str | None:
    """Not a change (a read) or unreadable (history rewritten): said, never silently skipped."""
    raw = c.raw if isinstance(c.raw, dict) else {}
    if c.source == "k8s_audit" and str(raw.get("verb", "")).lower() in READ_ONLY_VERBS:
        return f"read-only audit event (verb {raw.get('verb')}): nothing was changed"
    if c.object_kind is None and ("rewritten" in (c.path or "") or (c.sha or "").lower() == "unknown"):
        return (
            f"history of {c.repo or 'the repository'} rewritten at {c.at.isoformat()}: "
            "the change cannot be read (a gap in the record)"
        )
    return None


def _reason(change: ChangeEvent, mech: Mechanism | None, affected: list[str]) -> str:
    where = ", ".join(affected) or "no affected service identified"
    if mech and mech.path_level:
        return (
            f"{change.target} is a request-path object, but its mechanism ({mech.id}) "
            f"does not produce the observed failure mode"
        )
    return f"{change.target} is not an exact match for the affected service(s): {where}"


def search(
    changes: Iterable[ChangeEvent],
    signature: FailureSignature,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    value_rules: Mapping[str, Mapping[str, float]] | None = None,
    protocol: str | None = None,
) -> CandidateSearch:
    """Steps 2-3: search all sources in [since, until]; keep exact-object or request-path matches."""
    events = list(changes)
    rules = {k: dict(v) for k, v in (value_rules or {}).items()}
    affected = _affected(signature)
    counts = Counter(c.source for c in events)
    sources = [f"{s}: {counts.get(s, 0)}" for s in CHANGE_SOURCES]
    sources += [f"{s}: {n}" for s, n in sorted(counts.items()) if s not in CHANGE_SOURCES]
    candidates: list[Candidate] = []
    excluded: list[Excluded] = []
    for c in sorted(events, key=lambda e: (e.at, e.ref)):
        if since and c.at < since:
            excluded.append(
                Excluded(c.ref, c.target, f"outside the lookback window (before {since.isoformat()})")
            )
            continue
        if until and c.at > until:
            excluded.append(Excluded(c.ref, c.target, f"after the evaluation time {until.isoformat()}"))
            continue
        unusable = _unusable(c)
        if unusable:
            excluded.append(Excluded(c.ref, c.target or f"{c.source} event", unusable))
            continue
        mech = find(c.field, c.object_kind)
        matched = _match(c, mech, signature, affected)
        if matched is None:
            excluded.append(Excluded(c.ref, c.target, _reason(c, mech, affected)))
            continue
        notes = []
        if mech is None:
            notes.append(f"field {normalise_field(c.field)} is not in the mechanism catalogue")
        elif mech.requires_protocol and protocol and protocol != mech.requires_protocol:
            notes.append(f"{mech.id} needs {mech.requires_protocol}; this path speaks {protocol}")
        candidates.append(
            Candidate(
                change_ref=c.ref,
                source=c.source,
                object=c.target,
                field=normalise_field(c.field),
                previous=c.previous,
                current=c.current,
                direction=direction(c.previous, c.current),
                match=matched[0],
                matched_to=matched[1],
                mechanism=mech.id if mech else None,
                expected_signals=mech.signals if mech else (),
                explains_modes=mech.failure_modes if mech else (),
                mode_consistent=bool(mech and signature.mode.code in mech.failure_modes),
                harmful_direction=bool(mech and harmful(mech, c.previous, c.current)),
                effective_at=c.at,
                times={"committed_at": c.committed_at, "merged_at": c.merged_at, "synced_at": c.synced_at},
                author=c.author.id if c.author else None,
                author_kind=c.author.kind if c.author else None,
                sha=c.sha,
                message=c.message,
                is_emergency=bool(c.is_emergency),
                invalid_values=invalid_values(c.field, c.previous, c.current, rules),
                notes=notes,
            )
        )
    return CandidateSearch(candidates, excluded, sources, affected, (since, until))
