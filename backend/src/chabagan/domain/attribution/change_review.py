"""Change review for Part II (R10, Y8): every change in the lookback gets a rank or a stated reason.

Each change is a hypothesis with a prediction that the counters can test:

    mesh limit / outlier (catalogued field)  its Envoy signal moves after the change; the 503s carry the mesh
                                             flag at the caller (reporter=source, or the waypoint)
    application deploy (image / version)     application 5xx rise at both reporters on that service
    application flag / config                genuine 5xx at the upstream's own (destination) reporter

Order is mechanism first, then evidence, then timing; recency alone never ranks a change (BUILD_PLAN 4.9).
A change off the request path is ruled out by name, the newest one included, and a hole in the record
(history rewritten, stat not exported) is reported as a gap rather than skipped.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from chabagan.domain.attribution.candidates import APP_CONFIG_KINDS, READ_ONLY_VERBS, service_base
from chabagan.domain.attribution.counter_evidence import CALLER_REPORTERS, CounterEvidence
from chabagan.domain.attribution.mechanisms import direction, find, harmful
from chabagan.domain.attribution.principals import provenance
from chabagan.domain.attribution.ranking import AttributionDecision
from chabagan.domain.telemetry.models import ChangeEvent, LogLine

MESH_KINDS = ("DestinationRule", "VirtualService", "EnvoyFilter", "Sidecar", "PeerAuthentication")
RISE = 1.5  # "rose" = more than 1.5x the same span before the change


@dataclass(frozen=True)
class Ranked:
    rank: int | None  # None = ruled out or a gap
    object: str
    change_refs: list[str]
    source: str
    at: datetime
    hypothesis: str
    verdict: str  # "cause" | "rival" | "latent" | "gap" | "ruled_out"
    test: str
    result: str
    who: str = ""
    notes: list[str] = field(default_factory=list)
    mechanism: str | None = None


def owner(change: ChangeEvent, path: Sequence[str]) -> str | None:
    """The service a change acts on, when it is one on the request path (exact names, no fuzzy match)."""
    kind, name = change.object_kind or "", change.object_name or ""
    raw = change.raw if isinstance(change.raw, dict) else {}
    if kind in APP_CONFIG_KINDS:  # an application's own flag or config: `ledger.x`, `ledger-limits`
        return next(
            (s for s in path if name == s or re.match(rf"^{re.escape(service_base(s))}[.\-_]", name)), None
        )
    image = str(raw.get("image") or "")
    if image:
        svc = image.split("/")[-1].split(":", 1)[0]
        return svc if svc in path else None
    if change.path and re.search(r"(^|/)deployments?/", change.path):
        svc = change.path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        return svc if svc in path else None
    return name if name in path else None


def _hypothesis(change: ChangeEvent) -> str:
    raw = change.raw if isinstance(change.raw, dict) else {}
    if (change.object_kind or "") in APP_CONFIG_KINDS:
        return "application flag or config"
    if raw.get("image") or (change.path and re.search(r"(^|/)deployments?/", change.path)):
        return "application deploy"
    if (change.object_kind or "") in MESH_KINDS:
        return "mesh configuration"
    return "other"


def _history_gap(change: ChangeEvent) -> bool:
    return change.object_kind is None and (
        "rewritten" in (change.path or "") or (change.sha or "").lower() in ("unknown", "")
    )


def _span_rate(ev: CounterEvidence, svc: str, at: datetime, flagged: bool | None, both: bool) -> tuple:
    span = ev.as_of - at
    reporters = ("destination",) + (CALLER_REPORTERS if both else ())
    after = ev.errors(svc, reporters, at, ev.as_of, flagged)
    before = ev.errors(svc, reporters, at - span, at, flagged)
    return before, after


def review(
    changes: Sequence[ChangeEvent],
    decision: AttributionDecision,
    ev: CounterEvidence | None,
    edge: str,
    path: Sequence[str],
    as_of: datetime,
) -> list[Ranked]:
    claimed = set(decision.claim.change_refs) if decision.claim else set()
    tied = {r for c in decision.alternatives for r in c.change_refs}
    claim_sha = decision.claim.sha if decision.claim else None
    newest = max((c.at for c in changes if c.at <= as_of), default=None)
    out: list[Ranked] = []
    for c in sorted(changes, key=lambda e: (e.at, e.ref)):
        if c.at > as_of:
            continue
        target = c.target or f"{c.source} event"
        who = provenance(c)
        raw = c.raw if isinstance(c.raw, dict) else {}
        if _history_gap(c):
            out.append(
                Ranked(
                    None,
                    target,
                    [c.ref],
                    c.source,
                    c.at,
                    "unknown",
                    "gap",
                    "read the change history",
                    f"history of {c.repo or 'the repository'} was rewritten at {c.at.isoformat()} "
                    f"({c.message or 'no message'}): what changed there cannot be read",
                    who,
                )
            )
            continue
        if c.source == "k8s_audit" and str(raw.get("verb", "")).lower() in READ_ONLY_VERBS:
            out.append(
                Ranked(
                    None,
                    target,
                    [c.ref],
                    c.source,
                    c.at,
                    "none",
                    "ruled_out",
                    "audit verb",
                    f"read-only audit event (verb {raw.get('verb')}): nothing was changed",
                    who,
                )
            )
            continue
        svc = owner(c, path)
        hyp = _hypothesis(c)
        if svc is None:
            why = f"{target} is not on {edge}'s request path ({', '.join(path) or 'none seen'})"
            if c.at == newest:
                mins = int((as_of - c.at).total_seconds() // 60)
                why += (
                    f"; it is the most recent change ({mins} min before {as_of.isoformat()}): "
                    "recency is not evidence"
                )
            out.append(
                Ranked(None, target, [c.ref], c.source, c.at, hyp, "ruled_out", "request path", why, who)
            )
            continue
        if c.field and c.previous is not None and direction(c.previous, c.current) == "same":
            out.append(
                Ranked(
                    None,
                    target,
                    [c.ref],
                    c.source,
                    c.at,
                    hyp,
                    "ruled_out",
                    "value moved",
                    f"{c.field} {c.previous}->{c.current}: the value did not change",
                    who,
                )
            )
            continue
        mech = find(c.field, c.object_kind)
        tested = _tested(c, target, svc, hyp, ev, claimed, tied, who, claim_sha)
        out.append(replace(tested, mechanism=mech.id if mech else None))
    ranked = [r for r in out if r.rank is not None]
    order = {"cause": 0, "rival": 1, "latent": 2}
    ranked.sort(key=lambda r: (order.get(r.verdict, 3), -_strength(r), r.change_refs[0]))
    numbered = {id(r): i + 1 for i, r in enumerate(ranked)}
    return [_renumber(r, numbered.get(id(r))) for r in ranked] + [r for r in out if r.rank is None]


def _strength(r: Ranked) -> int:
    return 2 if "seen" in r.result else 1 if "not exported" in r.result else 0


def _renumber(r: Ranked, rank: int | None) -> Ranked:
    return replace(r, rank=rank)


def _tested(
    c: ChangeEvent,
    target: str,
    svc: str,
    hyp: str,
    ev: CounterEvidence | None,
    claimed: set[str],
    tied: set[str],
    who: str,
    claim_sha: str | None = None,
) -> Ranked:
    is_cause = c.ref in claimed
    verdict = "cause" if is_cause else "rival"
    mech = find(c.field, c.object_kind)
    if ev is None or not ev:
        return Ranked(
            1, target, [c.ref], c.source, c.at, hyp, verdict, "counters", "no counters to test", who
        )
    if hyp == "mesh configuration" and mech and not is_cause and not harmful(mech, c.previous, c.current):
        return Ranked(
            None,
            target,
            [c.ref],
            c.source,
            c.at,
            hyp,
            "ruled_out",
            "direction",
            f"{c.field} {c.previous}->{c.current} moves the safe way for {mech.id}: it cannot cause "
            f"{'/'.join(mech.failure_modes)}" + (" (a revert: it removes a cause)" if _is_revert(c) else ""),
            who,
        )
    if hyp == "mesh configuration" and mech and mech.signals:
        sig = mech.signals[0]
        moved = ev.signal(sig, c.at, ev.as_of)
        test = f"{sig} after {c.at.isoformat()}"
        if moved is None:
            return Ranked(
                1,
                target,
                [c.ref],
                c.source,
                c.at,
                hyp,
                verdict,
                test,
                f"{sig} is not exported (proxyStatsMatcher): a gap, not a zero",
                who,
            )
        if moved > 0:
            return Ranked(
                1,
                target,
                [c.ref],
                c.source,
                c.at,
                hyp,
                verdict,
                test,
                f"{mech.id}: {sig} seen (+{moved:g})",
                who,
            )
        if not is_cause and c.sha and c.sha == claim_sha:
            return Ranked(
                None,
                target,
                [c.ref],
                c.source,
                c.at,
                hyp,
                "ruled_out",
                test,
                f"red herring: same commit {c.sha} as the cause, but {c.field} {c.previous}->{c.current} "
                f"did not bind ({sig} stayed at 0)",
                who,
            )
        return Ranked(
            1,
            target,
            [c.ref],
            c.source,
            c.at,
            hyp,
            "cause" if is_cause else "latent",
            test,
            f"{mech.id} on the request path, but no {sig} since the change: the lowered limit has not bound "
            "yet (no overflow observed yet; it binds when concurrency peaks)",
            who,
        )
    if hyp == "application deploy":
        before, after = _span_rate(ev, svc, c.at, None, both=False)
        rose = after > RISE * before and after > 0
        test = f"application 5xx on {svc} at reporter=destination, after vs before {c.at.isoformat()}"
        res = f"{'rose' if rose else 'did not rise'}: {before:g} before, {after:g} after"
        return Ranked(
            1,
            target,
            [c.ref],
            c.source,
            c.at,
            hyp,
            "cause" if is_cause else "rival",
            test,
            res + ("" if rose else " — an application regression would show here"),
            who,
        )
    if hyp == "application flag or config":
        before, after = _span_rate(ev, svc, c.at, False, both=False)
        rose = after > RISE * before and after > 0
        test = f"genuine 5xx (no mesh flag) at {svc}'s own reporter after {c.at.isoformat()}"
        res = f"{'seen' if rose else 'not seen'}: {before:g} before, {after:g} after"
        v = verdict if rose or is_cause else "latent"
        return Ranked(1, target, [c.ref], c.source, c.at, hyp, v, test, res, who)
    note = f"field {c.field or '?'} has no catalogued mechanism"
    return Ranked(
        1,
        target,
        [c.ref],
        c.source,
        c.at,
        hyp,
        verdict if c.ref in tied | claimed else "latent",
        "mechanism",
        note,
        who,
    )


def discriminator(ranked: Sequence[Ranked], ev: CounterEvidence | None, edge: str) -> str | None:
    """The one measurement that separates the top cause from an application rival (scenario-agnostic)."""
    cause = next((r for r in ranked if r.verdict == "cause"), None)
    app = next((r for r in ranked if r.verdict == "rival" and r.hypothesis == "application deploy"), None)
    if not (cause and app and ev):
        return None
    calls = ev.failing_calls()
    flagged = [x for x in calls if x[0] in CALLER_REPORTERS and x[3] not in ("", "-")]
    genuine = [x for x in calls if x[0] == "destination" and x[3] in ("", "-")]
    if flagged:
        rep, _, up, flag, n = flagged[0]
        mesh = f"{flag} at reporter={rep} on calls to {up} (+{n:g})"
    else:
        mesh = "no mesh-flagged 5xx at the caller"
    app_side = ", ".join(f"{svc} {n:g}" for _, _, svc, _, n in genuine) or "none"
    return (
        f"discriminator: {mesh} vs application 503 at both reporters (destination-reported 5xx in the "
        f"window: {app_side}) — {app.result.split(':')[0]} on {edge}'s side, so {cause.object} ranks first"
    )


_SATURATED = re.compile(
    r"(pool exhausted|exhausted|saturat|too many connections|connection limit|no connections? available)",
    re.IGNORECASE,
)


def saturated_dependency(logs: Sequence[LogLine], services: Sequence[str]) -> tuple[str, str] | None:
    """(name, log ref) of a dependency a failing service reports as saturated, outside the mesh."""
    for x in logs:
        if x.service in services and _SATURATED.search(x.message or ""):
            system = (x.attributes or {}).get("db.system")
            what = (
                f"{system} database pool"
                if system
                else "database pool"
                if "db" in x.message.lower()
                else "dependency"
            )
            return f"{x.service} {what}", x.ref
    return None


def alert_storm(logs: Sequence[LogLine], seconds: int = 60, minimum: int = 5) -> list[LogLine]:
    """Alert log lines from many services inside one short span: one storm, to be grouped."""
    alerts = sorted([x for x in logs if (x.attributes or {}).get("alertname")], key=lambda x: x.ts)
    best: list[LogLine] = []
    for i, first in enumerate(alerts):
        group = [x for x in alerts[i:] if (x.ts - first.ts).total_seconds() <= seconds]
        if len({x.service for x in group}) > len({x.service for x in best}):
            best = group
    return best if len({x.service for x in best}) >= minimum else []


def as_dict(r: Ranked) -> dict:
    return {
        "rank": r.rank,
        "object": r.object,
        "change_refs": list(r.change_refs),
        "source": r.source,
        "at": r.at.isoformat(),
        "hypothesis": r.hypothesis,
        "verdict": r.verdict,
        "test": r.test,
        "result": r.result,
        "who": r.who,
        "mechanism": r.mechanism,
    }


def _is_revert(c: ChangeEvent) -> bool:
    return (c.message or "").lstrip().lower().startswith("revert")
