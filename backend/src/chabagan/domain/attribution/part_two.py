"""Part II decision shaping (R10, Y8): fold the change review, the counters and the incident kind into the
decision the rules made, without letting any of them pick a cause by recency.

    with_review       ruled-out reasons come from the review (rank, test, result); the discriminator is
                      named; a dependency cause exonerates the mesh when no mesh object on the path changed
    scoped            a no-data alert or a single-merchant SLI is not a change-caused failure: declined with
                      the reason, the ranked changes still listed for review
    with_counter_gaps scrape gaps and unreadable history become gap items (and "missing" when declined)
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from chabagan.domain.attribution.change_review import MESH_KINDS, Ranked
from chabagan.domain.attribution.counter_evidence import CALLER_REPORTERS, CounterEvidence, upstream_of
from chabagan.domain.attribution.evidence import EvidenceBundle, EvidenceItem
from chabagan.domain.attribution.failure_modes import MESH_FLAGS
from chabagan.domain.attribution.mechanisms import CATALOGUE, normalise_field
from chabagan.domain.attribution.ranking import AttributionDecision, Claim, FieldChange, RuledOut
from chabagan.domain.telemetry.models import ChangeEvent, LogLine


def request_path(
    service: str, spans: Iterable[tuple[str | None, str, str | None]], counters: CounterEvidence | None
) -> list[str]:
    """The edge service and every upstream it calls, from CLIENT spans and caller-side counters."""
    ups = {up for svc, kind, up in spans if svc == service and kind == "CLIENT" and up}
    for m in counters.moves if counters else []:
        lab = m.series.labels
        if lab.get("source_workload") == service or lab.get("workload") == service:
            up = upstream_of(lab)
            if up and up != service:
                ups.add(up)
    return [service, *sorted(ups)]


def counter_mode(counters: CounterEvidence) -> str | None:
    """Failure mode read from counters when no span or log says it (e.g. traces sampled out)."""
    for reporter, _, _, flag, _ in counters.failing_calls():
        if reporter in CALLER_REPORTERS and flag in MESH_FLAGS:
            return flag
    calls = counters.failing_calls()
    reporters = {r for r, *_ in calls}
    return "NONE" if "destination" in reporters and reporters & set(CALLER_REPORTERS) else None


def _reason_for(r: Ranked) -> str:
    if r.rank is None:
        return r.result
    return f"ranked {r.rank} ({r.verdict}, {r.hypothesis}): {r.test} — {r.result}"


def with_review(
    decision: AttributionDecision,
    ranked: Sequence[Ranked],
    disc: str | None,
    dependency: tuple[str, str] | None,
    path: Sequence[str],
) -> AttributionDecision:
    if not ranked:
        return decision
    by_ref = {ref: r for r in ranked for ref in r.change_refs}
    chosen = set(decision.claim.change_refs) if decision.claim else set()
    ruled: list[RuledOut] = []
    for ro in decision.ruled_out:
        r = next((by_ref[x] for x in ro.evidence_refs if x in by_ref), None)
        ruled.append(RuledOut(ro.candidate, _reason_for(r), ro.evidence_refs) if r else ro)
    notes = list(decision.notes)
    notes += [f"{r.object} ({'/'.join(r.change_refs)}): {r.result}" for r in ranked if r.verdict == "latent"]
    reason = decision.reason
    if disc:
        notes.append(disc)
        reason = f"{reason}; {disc}"
    if decision.cause_kind == "dependency":
        mesh = [r for r in ranked if r.rank is not None and r.hypothesis == "mesh configuration"]
        if not mesh:
            ruled.append(
                RuledOut(
                    "mesh configuration",
                    f"no mesh object on the request path ({', '.join(path)}) changed in the lookback and the "
                    "503s carry no mesh flag at either reporter: the mesh is exonerated",
                )
            )
        if dependency:
            notes.append(f"{dependency[0]} named by {dependency[1]}: the cause is outside the mesh")
    ruled = [ro for ro in ruled if not set(ro.evidence_refs) & chosen] if chosen else ruled
    return replace(decision, ruled_out=ruled, notes=notes, reason=reason)


def scoped(decision: AttributionDecision, kind: str | None, subject: str | None) -> AttributionDecision:
    if kind == "no_data":
        why = (
            f"no-data alert ({subject or 'scrape gap'}): telemetry is missing, which is a gap in what can be "
            "seen, not a failure with a cause; nothing is attributed"
        )
    elif kind == "merchant":
        why = (
            f"failure scoped to merchant {subject} inside a healthy aggregate: a change on the shared "
            "request path would fail every merchant, so no mesh change is called its cause; changes "
            "listed for review"
        )
    else:
        return decision
    return replace(
        decision,
        status="UNATTRIBUTED",
        support="insufficient",
        cause_kind="none",
        claim=None,
        alternatives=[],
        subject=None,
        reason=why,
        notes=[*decision.notes, why],
    )


def with_counter_gaps(
    bundle: EvidenceBundle,
    decision: AttributionDecision,
    ranked: Sequence[Ranked],
    counters: CounterEvidence | None,
    onset,
) -> EvidenceBundle:
    items = list(bundle.items)
    missing = list(bundle.missing)
    if counters is not None:
        missing = [m for m in missing if m != "no metric samples"] if counters else missing
    declined = decision.status != "ATTRIBUTED"
    for r in ranked:
        if r.verdict == "gap":
            items.append(EvidenceItem("query", None, r.result, f"changes(ref={r.change_refs[0]})", "gap"))
            missing.append(r.result)
        elif "not exported" in r.result:
            items.append(EvidenceItem("query", None, r.result, r.test, "gap", about=r.object))
            missing.append(r.result)
    for a, b in counters.gaps() if counters else []:
        text = f"scrape gap {a.isoformat()} to {b.isoformat()}: no data, never read as zero errors"
        items.append(EvidenceItem("query", None, text, "counters with null points", "gap"))
        if declined:
            missing.append(text)
    if counters is not None and onset is not None:
        top = counters.dominant()
        if top is not None:
            items.append(
                EvidenceItem(
                    "metric",
                    top.ref,
                    f"onset {onset.isoformat()}: {top.label()} began to rise after a quiet spell",
                    top.label(),
                    "supports",
                )
            )
    return EvidenceBundle(items, missing)


def storm_note(storm: Sequence[LogLine]) -> str:
    services = sorted({x.service for x in storm if x.service})
    span = (storm[-1].ts - storm[0].ts).total_seconds() if storm else 0
    return (
        f"alert storm: {len(services)} services alerted within {max(span, 60.0) / 60:.0f} min: grouped "
        "under this incident as related alerts, not opened as separate incidents; one upstream cause "
        "is analysed"
    )


def cause_removed(
    decision: AttributionDecision, changes: Sequence[ChangeEvent], counters: CounterEvidence | None
) -> AttributionDecision:
    """A later change that puts the claimed field back: say the cause is gone, and whether errors went too.

    Cause removed and symptom resolved are separate facts (R12): errors that continue after the restore
    mean something else now sustains the failure (e.g. retries), not that the attribution was wrong.
    """
    claim = decision.claim
    if claim is None:
        return decision
    for ch in claim.changes:
        later = [
            c
            for c in changes
            if c.target == claim.object
            and c.at > claim.effective_at
            and normalise_field(c.field) == ch.field
            and c.current == ch.previous
        ]
        if not later:
            continue
        undo = min(later, key=lambda c: (c.at, c.ref))
        note = f"cause removed: {undo.ref} at {undo.at.isoformat()} restored {ch.field}={ch.previous}"
        upstream = claim.object.split("/", 1)[-1]
        if counters:  # every 5xx on calls to the upstream, whatever its flag: the symptom, not the mechanism
            settle = undo.at + timedelta(minutes=2)
            after = counters.errors(upstream, CALLER_REPORTERS, settle, counters.as_of)
            still = counters.errors(upstream, CALLER_REPORTERS, settle, counters.as_of, flagged=False)
            if after > 0:
                note += f"; symptom persists: {after:g} failed calls to {upstream} after it" + (
                    f", {still:g} of them genuine 503s with no mesh flag (overload sustained)"
                    if still
                    else ""
                )
            else:
                note += "; symptom cleared after it"
        return replace(decision, notes=[*decision.notes, note], reason=f"{decision.reason}; {note}")
    return decision


LATENCY_MECHANISMS = ("outlier_ejection_tightened", "outlier_ejection_widened", "pool_connections_lowered")


def waypoint_radius(counters: CounterEvidence | None) -> str | None:
    """Ambient mode: a limit at a shared waypoint fails every client behind it, not only the edge service."""
    calls = [c for c in counters.failing_calls() if c[0] == "waypoint"] if counters else []
    if not calls or counters is None:
        return None
    by_up: dict[str, dict[str, float]] = {}
    for _, caller, up, _, n in calls:
        by_up.setdefault(up, {})[caller or "?"] = by_up.get(up, {}).get(caller or "?", 0.0) + n
    up, callers = max(by_up.items(), key=lambda kv: (sum(kv[1].values()), kv[0]))
    workload = next(
        (
            m.series.labels["workload"]
            for m in counters.moves
            if m.series.labels.get("workload", "").endswith("-waypoint")
            and upstream_of(m.series.labels) == up
        ),
        f"{up} waypoint",
    )
    radius = ", ".join(f"{c} ({n:g} failed)" for c, n in sorted(callers.items(), key=lambda kv: -kv[1]))
    return (
        f"ambient mode: the limit is enforced at {up}'s shared waypoint ({workload}), not in a caller's "
        f"sidecar; blast radius is every client through it: {radius}"
    )


def latency_cause(
    decision: AttributionDecision,
    ranked: Sequence[Ranked],
    changes: Sequence[ChangeEvent],
    kind: str | None,
    counters: CounterEvidence | None,
    onset: datetime | None,
) -> AttributionDecision:
    """A latency SLI with no 5xx: a mesh change whose own signal moved and whose mechanism adds latency."""
    if kind != "latency" or decision.status == "ATTRIBUTED" or counters is None:
        return decision
    hits = [r for r in ranked if r.mechanism in LATENCY_MECHANISMS and "seen" in r.result and r.rank]
    if len({r.object for r in hits}) != 1:
        return decision
    refs = {x for r in hits for x in r.change_refs}
    events = sorted([c for c in changes if c.ref in refs], key=lambda c: (c.at, c.ref))
    first = events[0]
    mechs = sorted({r.mechanism for r in hits if r.mechanism})
    signal = next((m.signals[0] for m in CATALOGUE if m.id in mechs and m.signals), "")
    peak = counters.signal(signal, first.at, counters.as_of) or 0.0
    if "ejection" in signal:
        detail = (
            f"{peak:g} host(s) ejected at peak ({signal}) and no 503s: the remaining hosts carry the load, "
            "so latency rises (partial ejection); the total host count is not in the data"
        )
    else:
        detail = f"{signal} +{peak:g}: requests queue for connections, latency rises before any overflow"
    timing = "before_onset" if onset is None or first.at <= onset else "after_onset_unsynced"
    claim = Claim(
        object=first.target or "",
        change_refs=[c.ref for c in events],
        changes=[FieldChange(normalise_field(c.field), c.previous, c.current) for c in events],
        sha=first.sha,
        mechanisms=mechs,
        signals={signal: "seen"},
        timing=timing,
        effective_at=first.at,
        times={
            "committed_at": first.committed_at,
            "merged_at": first.merged_at,
            "synced_at": first.synced_at,
        },
        mechanism_match=True,
        strength=2,
        author=first.author.id if first.author else None,
        author_kind=first.author.kind if first.author else None,
        is_emergency=bool(first.is_emergency),
        message=first.message,
        invalid_values=[],
        notes=[detail],
    )
    changed = "; ".join(f"{c.field} {c.previous}->{c.current}" for c in claim.changes)
    return replace(
        decision,
        status="ATTRIBUTED",
        support="supported",
        cause_kind="change",
        claim=claim,
        alternatives=[],
        reason=f"latency SLI, no 5xx: {claim.object}: {changed} ({', '.join(mechs)}; {detail})",
        ruled_out=[ro for ro in decision.ruled_out if not set(ro.evidence_refs) & refs],
        notes=[*decision.notes, detail],
    )


def declined_reason(
    decision: AttributionDecision, missing: Sequence[str], counters: CounterEvidence | None
) -> str:
    """A calibrated "insufficient evidence": everything missing, plus what the counters do show."""
    if decision.status != "UNATTRIBUTED" or not decision.reason.startswith("not enough evidence"):
        return decision.reason
    text = "not enough evidence to name a cause: " + "; ".join(missing or ["no evidence explains it"])
    top = counters.dominant() if counters else None
    if top is not None and counters is not None:
        text += (
            f". What is visible: {top.label()} +{top.amount(counters.since, counters.as_of):g} in the last "
            f"{int(counters.window.total_seconds() // 60)} min, but no readable change explains it"
        )
    return text


def mesh_unchanged(
    decision: AttributionDecision,
    ranked: Sequence[Ranked],
    changes: Sequence[ChangeEvent],
    path: Sequence[str],
) -> AttributionDecision:
    """When no mesh object on the request path changed, say so: the mesh is not the suspect."""
    if not ranked or any(r.rank is not None and r.hypothesis == "mesh configuration" for r in ranked):
        return decision
    repos = sorted({c.repo for c in changes if c.repo and (c.object_kind or "") in MESH_KINDS})
    where = ", ".join(repos) or "mesh configuration"
    note = (
        f"{where} unchanged on the request path ({', '.join(path)}) in the lookback: "
        "the mesh is not the suspect"
    )
    return replace(decision, notes=[*decision.notes, note])
