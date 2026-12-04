"""Rank, rule out, decline (BUILD_PLAN 4.9 steps 4-8, Y5 S3).

Order of evidence: mechanism match -> evidence strength -> timing plausibility. Recency alone never wins:
two claims that tie on the evidence are both reported as "correlated" and the incident needs review.
A change with the right timing but no mechanism signal is "correlated with", never "the cause".
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from chabagan.domain.attribution.candidates import Candidate, CandidateSearch
from chabagan.domain.attribution.failure_modes import MESH_FLAGS, FailureSignature
from chabagan.domain.attribution.mechanisms import find

SUPPORT = ("supported", "correlated", "insufficient")
STATUSES = ("ATTRIBUTED", "NEEDS_REVIEW", "UNATTRIBUTED")
CAUSE_KINDS = ("change", "pod", "dependency", "none")
EVIDENCE_KINDS = {
    "metric": "metric samples",
    "log": "log lines",
    "span": "trace spans",
    "change": "change events",
}


@dataclass(frozen=True)
class FieldChange:
    field: str
    previous: str | None
    current: str | None


@dataclass(frozen=True)
class RuledOut:
    candidate: str
    reason: str
    evidence_refs: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Claim:
    """One cause claim: all field changes of one commit on one object (e.g. two fields, one commit)."""

    object: str
    change_refs: list[str]
    changes: list[FieldChange]
    sha: str | None
    mechanisms: list[str]
    signals: dict[str, str]  # expected signal -> "seen" | "absent" | "gap"
    timing: str  # "before_onset" | "after_onset_unsynced" | "after_onset"
    effective_at: datetime
    times: dict[str, datetime | None]
    mechanism_match: bool
    strength: int  # 2 signal seen, 1 gap / flags only, 0 signal absent
    author: str | None
    author_kind: str | None
    is_emergency: bool
    message: str | None
    invalid_values: list[str]
    notes: list[str]

    @property
    def score(self) -> tuple[int, int, int]:
        return (int(self.mechanism_match), self.strength, _TIMING_SCORE[self.timing])


@dataclass(frozen=True)
class AttributionDecision:
    status: str  # STATUSES
    support: str  # SUPPORT
    cause_kind: str  # CAUSE_KINDS
    failure_mode: str
    claim: Claim | None
    alternatives: list[Claim]  # tied claims, all reported as "correlated"
    subject: str | None  # pod / dependency name when the cause is not a change
    ruled_out: list[RuledOut]
    missing: list[str]
    sources_searched: list[str]
    reason: str
    notes: list[str] = field(default_factory=list)


_TIMING_SCORE = {"before_onset": 2, "after_onset_unsynced": 1, "after_onset": 0}


@dataclass(frozen=True)
class Observed:
    """What the evidence shows, gathered by the use case through the query ports."""

    signals: Mapping[str, float]  # metric name -> total in the window; a name not present means no samples
    subset_errors: Mapping[str, int]  # subset label -> failed requests on it
    available: Mapping[str, int]  # evidence kind ("metric", "log", "span", "change") -> how many items exist
    onset: datetime
    exported: Callable[[str], bool] = lambda _name: True
    dependency: str | None = None  # a dependency named by evidence as saturated (cause outside the mesh)
    context_notes: tuple[str, ...] = ()


def _signal_status(name: str, cand: Candidate, obs: Observed) -> str:
    mech = find(cand.field, cand.object.split("/", 1)[0])
    if mech and mech.subset_signal:
        subset = cand.matched_to.rsplit(" subset ", 1)[-1] if " subset " in cand.matched_to else None
        return "seen" if subset and obs.subset_errors.get(subset, 0) > 0 else "absent"
    if not obs.exported(name):
        return "gap"
    if name not in obs.signals:
        return "gap"  # no samples at all: missing telemetry, not a contradiction
    return "seen" if obs.signals[name] > 0 else "absent"


def _timing(cand: Candidate, onset: datetime) -> str:
    if cand.effective_at <= onset:
        return "before_onset"
    if cand.times.get("synced_at") is None and cand.times.get("merged_at") is None:
        return "after_onset_unsynced"
    return "after_onset"


def _claims(cands: list[Candidate], obs: Observed) -> list[Claim]:
    groups: dict[tuple[str, str], list[Candidate]] = {}
    for c in cands:
        groups.setdefault((c.object, c.sha or c.change_ref), []).append(c)
    claims = []
    for (obj, _), members in groups.items():
        members.sort(key=lambda c: c.change_ref)
        signals = {s: _signal_status(s, c, obs) for c in members for s in c.expected_signals}
        herring = _red_herrings(members, signals)
        if herring:  # one commit, two fields: only the field whose own signal moved is the cause
            members = [c for c in members if c not in herring]
            signals = {s: v for s, v in signals.items() if any(s in c.expected_signals for c in members)}
        matched = [c for c in members if c.mode_consistent and (c.harmful_direction or _from_invalid(c))]
        if not matched:
            strength = 0
        elif not signals:
            strength = 1  # mechanism has no counter (e.g. timeout): the failure-mode flags carry it
        else:
            relevant = {s for c in matched for s in c.expected_signals}
            states = {signals[s] for s in relevant}
            strength = 2 if "seen" in states else 1 if "gap" in states else 0
        first = members[0]
        timing = _timing(first, obs.onset)
        notes = [n for c in members for n in c.notes]
        notes += [
            f"{h.field} {h.previous}->{h.current} ({h.change_ref}) is a red herring: "
            f"{', '.join(h.expected_signals)} did not move, while the other field's signal did"
            for h in herring
        ]
        if timing == "after_onset_unsynced":
            notes.append(
                f"recorded time {first.effective_at.isoformat()} is after the onset {obs.onset.isoformat()}, "
                "but only a commit time is known: when the config took effect is not recorded"
            )
        if any(_from_invalid(c) for c in members):
            notes.append("the previous value was invalid, so 'raised' or 'lowered' is not meaningful")
        claims.append(
            Claim(
                object=obj,
                change_refs=[c.change_ref for c in members],
                changes=[FieldChange(c.field, c.previous, c.current) for c in members],
                sha=first.sha,
                mechanisms=sorted({c.mechanism for c in members if c.mechanism}),
                signals=signals,
                timing=timing,
                effective_at=first.effective_at,
                times=first.times,
                mechanism_match=bool(matched),
                strength=strength,
                author=first.author,
                author_kind=first.author_kind,
                is_emergency=any(c.is_emergency for c in members),
                message=first.message,
                invalid_values=[v for c in members for v in c.invalid_values],
                notes=notes,
            )
        )
    return claims


def _red_herrings(members: list[Candidate], signals: dict[str, str]) -> list[Candidate]:
    def seen(c: Candidate) -> bool:
        return any(signals.get(s) == "seen" for s in c.expected_signals)

    def absent(c: Candidate) -> bool:
        return bool(c.expected_signals) and all(signals.get(s) == "absent" for s in c.expected_signals)

    if not any(seen(c) for c in members):
        return []
    return [c for c in members if absent(c)]


def _from_invalid(c: Candidate) -> bool:
    return any(v.startswith("previous value") for v in c.invalid_values) and c.mode_consistent


def _why_not(claim: Claim, top: Claim | None, sig: FailureSignature) -> str:
    if not claim.mechanism_match:
        mech = ", ".join(claim.mechanisms) or "no catalogued mechanism"
        ch = "; ".join(f"{c.field} {c.previous}->{c.current}" for c in claim.changes)
        return f"{ch}: {mech} does not explain {sig.mode.code} in this direction"
    if claim.strength == 0:
        absent = [s for s, v in claim.signals.items() if v == "absent"]
        return f"the expected signal is absent ({', '.join(absent)} = 0)"
    if claim.timing == "after_onset":
        return f"took effect at {claim.effective_at.isoformat()}, after the failures began"
    if top is not None:
        return f"weaker evidence than {top.object} ({'/'.join(top.change_refs)})"
    return "not selected"


def _generic(sig: FailureSignature) -> list[RuledOut]:
    out = []
    if sig.mode.code != "UC" and not sig.pods:
        out.append(RuledOut("pod crash", "no single pod is named in the failing calls"))
    if sig.mode.code != "UT":
        out.append(RuledOut("timeout", "no deadline breach (no 504 UT in the failing calls)"))
    if sig.mode.code in MESH_FLAGS and sig.mode.code != "UC" and not sig.failing_services:
        out.append(
            RuledOut("genuine upstream error", "the upstream's own server side did not report the failure")
        )
    return out


def _missing(obs: Observed) -> list[str]:
    return [f"no {label}" for kind, label in EVIDENCE_KINDS.items() if obs.available.get(kind, 0) == 0]


def decide(search: CandidateSearch, sig: FailureSignature, obs: Observed) -> AttributionDecision:
    """Steps 4-8: mechanism check, rank, rule out, decline."""
    claims = sorted(_claims(search.candidates, obs), key=lambda c: (c.score, c.effective_at), reverse=True)
    missing = _missing(obs)
    excluded = [RuledOut(e.object, e.reason, [e.change_ref]) for e in search.excluded]
    generic = _generic(sig)
    notes = list(sig.notes) + list(sig.disagreements) + list(obs.context_notes)

    def build(status, support, kind, claim, alts, subject, reason, extra_ruled=()):
        chosen = {id(c) for c in ([claim] if claim else []) + alts}
        ruled = [
            RuledOut(c.object, _why_not(c, claim, sig), c.change_refs) for c in claims if id(c) not in chosen
        ]
        return AttributionDecision(
            status=status,
            support=support,
            cause_kind=kind,
            failure_mode=sig.mode.code,
            claim=claim,
            alternatives=alts,
            subject=subject,
            ruled_out=ruled + list(extra_ruled) + excluded + generic,
            missing=missing,
            sources_searched=search.sources_searched,
            reason=reason,
            notes=notes,
        )

    usable = [c for c in claims if c.mechanism_match and c.strength >= 1 and c.timing != "after_onset"]
    if usable:
        top = usable[0]
        tied = [c for c in usable[1:] if c.score == top.score]
        if tied:  # recency never breaks a tie
            return build(
                "NEEDS_REVIEW",
                "correlated",
                "change",
                None,
                [top, *tied],
                None,
                "several changes explain the failure equally well: "
                + ", ".join(f"{c.object} ({'/'.join(c.change_refs)})" for c in [top, *tied]),
            )
        changes = "; ".join(f"{c.field} {c.previous}->{c.current}" for c in top.changes)
        how = "signal seen" if top.strength == 2 else "failure-mode flags (signal not in telemetry)"
        return build(
            "ATTRIBUTED",
            "supported",
            "change",
            top,
            [],
            None,
            f"{top.object}: {changes} ({', '.join(top.mechanisms)}; {how}; {top.timing.replace('_', ' ')})",
        )

    if sig.mode.code == "UC" and sig.pods:
        pod = sig.pods[0]
        return build(
            "ATTRIBUTED",
            "supported",
            "pod",
            None,
            [],
            pod,
            f"no config change explains it; one pod fails: {pod} ({sig.mode.meaning})",
        )
    if sig.mode.code == "NONE" and obs.dependency:
        return build(
            "ATTRIBUTED",
            "supported",
            "dependency",
            None,
            [],
            obs.dependency,
            f"genuine errors at both reporters and {obs.dependency} is saturated: cause outside the mesh",
        )
    weak = [c for c in claims if c.timing != "after_onset"]
    if weak:
        top = weak[0]
        return build(
            "NEEDS_REVIEW",
            "correlated",
            "change",
            None,
            [top],
            None,
            f"correlated with {top.object} ({'/'.join(top.change_refs)}), "
            f"but {_why_not(top, None, sig)}: not called the cause",
        )
    gaps = missing or ["no change, pod or dependency evidence explains the failure"]
    return build(
        "UNATTRIBUTED",
        "insufficient",
        "none",
        None,
        [],
        None,
        "not enough evidence to name a cause: " + "; ".join(gaps),
    )


def observed_from(
    signals: Iterable[tuple[str, float]], subset_errors: Mapping[str, int] | None = None, **kw
) -> Observed:
    """Small builder: sum metric samples by name."""
    totals: dict[str, float] = {}
    for name, value in signals:
        totals[name] = totals.get(name, 0.0) + (value or 0.0)
    return Observed(signals=totals, subset_errors=dict(subset_errors or {}), **kw)
