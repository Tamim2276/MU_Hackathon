"""AttributeCause (BUILD_PLAN 4.9, Y5 S5): evidence via the query ports -> one Attribution -> the incident.

Evidence is read only through the telemetry ports, as of the scenario clock. The four AI calls go through
Ragib's `GuardedReasoning` (rules-only until R6); the rules here still decide: a model can add caution or a
narrative, never change which object is the cause. Untrusted text (logs, commit messages) is data.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from chabagan.application.ports.analysis import AttributionSink, AttributionStore, DetectionStore
from chabagan.application.ports.clock import Clock
from chabagan.application.ports.context import PlatformContext
from chabagan.application.ports.reasoning import (
    IntentRequest,
    LogClassificationRequest,
    LogLineIn,
    NarrativeRequest,
    OwnerRequest,
    SpanIn,
)
from chabagan.application.ports.telemetry import (
    ChangeEventQuery,
    LogQuery,
    MetricsQuery,
    RunRepository,
    TraceQuery,
)
from chabagan.domain.attribution.attribution import Attribution, downgrade, failed_remediation, subject_of
from chabagan.domain.attribution.candidates import search
from chabagan.domain.attribution.evidence import link_evidence
from chabagan.domain.attribution.failure_modes import MESH_FLAGS, failure_signature, from_log, from_span
from chabagan.domain.attribution.mechanisms import normalise_field, plan_mechanism
from chabagan.domain.attribution.ranking import decide, observed_from
from chabagan.domain.shared.errors import NotFound
from chabagan.domain.shared.serial import jsonable
from chabagan.domain.telemetry.context import stat_exported
from chabagan.domain.telemetry.models import LogLine, Span

PART_TWO_KINDS = ("advanced", "agentic")
ALL_HISTORY = datetime(1970, 1, 1, tzinfo=UTC)  # Part I: every revision in the file is searched


class AttributeCause:
    def __init__(
        self,
        metrics: MetricsQuery,
        logs: LogQuery,
        traces: TraceQuery,
        changes: ChangeEventQuery,
        runs: RunRepository,
        context: PlatformContext,
        clock: Clock,
        reasoning: Any,  # GuardedReasoning: classify_logs / judge_intent / correlate_owner / narrate
        incidents: AttributionSink,
        store: AttributionStore,
        value_rules: Mapping[str, Mapping[str, float]] | None = None,
        lookback_hours: float = 72.0,
        detections: DetectionStore | None = None,
    ) -> None:
        self.metrics, self.logs, self.traces, self.changes = metrics, logs, traces, changes
        self.runs, self.context, self.clock = runs, context, clock
        self.reasoning, self.incidents, self.store = reasoning, incidents, store
        self.value_rules = dict(value_rules or {})
        self.lookback = timedelta(hours=lookback_hours)
        self.detections = detections

    # ------------------------------------------------------------------------------------------------------

    def attribute(self, incident_id: str, actor: str = "attribution") -> Attribution:
        """AnalysisService.attribute: run and service come from the detection that opened the incident."""
        records = self.detections.list() if self.detections else []
        rec = next((r for r in records if r.incident_id == incident_id), None)
        if rec is None:
            raise NotFound("incident", incident_id)
        return self.run(incident_id, rec.run_id, rec.service, actor=actor)

    def run(
        self,
        incident_id: str,
        run_id: str,
        service: str,
        at: datetime | None = None,
        actor: str = "attribution",
    ) -> Attribution:
        attribution = self.analyse(incident_id, run_id, service, at)
        body = jsonable(attribution)
        aid = self.store.add(incident_id, run_id, body)
        attribution = attribution.with_id(aid)
        if attribution.decision == "ATTRIBUTED":
            self.incidents.propose_attribution(incident_id, attribution, actor)
        else:
            self.incidents.decline_attribution(incident_id, attribution.reason, attribution.missing, actor)
        return attribution

    def analyse(self, incident_id: str, run_id: str, service: str, at: datetime | None = None) -> Attribution:
        run = self.runs.get(run_id)
        if run is None:
            raise NotFound("run", run_id)
        as_of = at or self.clock.now(run_id)
        start = run.window_start
        queries: list[str] = []

        span_res = self.traces.spans(run_id, start, as_of)
        log_res = self.logs.logs(run_id, start, as_of)
        metric_res = self.metrics.window_metrics(run_id)
        req_res = self.metrics.requests(run_id, start, as_of)
        since = None if run.kind not in PART_TWO_KINDS else as_of - self.lookback
        change_res = self.changes.changes(run_id, since or ALL_HISTORY, as_of)
        for r in (span_res, log_res, metric_res, req_res, change_res):
            queries.append(r.query)
        spans: list[Span] = list(span_res.items)
        logs: list[LogLine] = list(log_res.items)
        metrics = [m for m in metric_res.items if m.window_end <= as_of]
        ctx = self.runs.context(run_id)
        mesh = self.context.mesh(run_id)

        # AI call 1: classify untrusted log text (structured flags still win in the classifier)
        hints, log_answer = self._classify_logs(run_id, logs)
        sig = failure_signature([from_span(s) for s in spans] + [from_log(x) for x in logs], hints)

        found = search(
            change_res.items,
            sig,
            since=since,
            until=as_of,
            value_rules=self.value_rules,
            protocol=mesh.protocol,
        )
        failed = [r for r in req_res.items if r.failed and r.service == service]
        subset_errors = {"canary": sum(1 for r in failed if r.is_canary)}
        obs = observed_from(
            [(m.name, m.value) for m in metrics],
            {k: v for k, v in subset_errors.items() if v},
            available={
                "metric": len(metrics),
                "log": len(logs),
                "span": len(spans),
                "change": len(change_res.items),
            },
            onset=min((r.ts for r in failed), default=start),
            exported=lambda name: stat_exported(ctx, name),
            context_notes=tuple(self._context_notes(ctx)),
        )
        decision = decide(found, sig, obs)
        unconfirmed = self._logs_do_not_confirm(logs, sig, hints)
        if unconfirmed:
            decision = downgrade(decision, unconfirmed)
        attempt = ctx.get("remediation_attempt")
        decision = failed_remediation(
            decision,
            attempt if isinstance(attempt, dict) else None,
            self.value_rules,
            [(x.ref, x.message) for x in logs],
        )
        evidence = link_evidence(
            decision,
            sig,
            metrics=metrics,
            logs=logs,
            spans=spans,
            changes=change_res.items,
            edge_service=service,
        )

        # AI calls 2-4: intent of the claimed change, caller/callee, narrative (rules decide; these explain)
        intent, intent_answer = self._intent(run_id, decision, as_of, ctx)
        owner_answer = self.reasoning.correlate_owner(OwnerRequest(run_id, [self._span_in(s) for s in spans]))
        kind, name, field_changes = subject_of(decision)
        claim = decision.claim or (decision.alternatives[0] if decision.alternatives else None)
        facts = {
            "service": service,
            "failure_mode": sig.mode.code,
            "decision": decision.status,
            "cause": f"{kind}/{name}" if kind else None,
            "change_ref": "/".join(claim.change_refs) if claim else None,
            "changes": [f"{c.field}: {c.previous} -> {c.current}" for c in field_changes],
            "reason": decision.reason,
            "unresolved": list(evidence.missing),
        }
        story = self.reasoning.narrate(NarrativeRequest(run_id, facts))
        answers = [a for a in (log_answer, intent_answer, owner_answer, story) if a is not None]
        produced_by = sorted({a.produced_by for a in answers})
        return Attribution(
            id=None,
            incident_id=incident_id,
            run_id=run_id,
            status="proposed" if decision.status == "ATTRIBUTED" else "declined",
            decision=decision.status,
            cause_kind=decision.cause_kind,
            object_kind=kind,
            object_name=name,
            changes=field_changes,
            change_ref=claim.change_refs[0] if claim else None,
            change_refs=list(claim.change_refs) if claim else [],
            failure_mode=sig.mode.code,
            mechanism=", ".join(claim.mechanisms) if claim and claim.mechanisms else None,
            support=decision.support,
            evidence=evidence.items,
            ruled_out=decision.ruled_out,
            missing=evidence.missing,
            sources_searched=decision.sources_searched,
            reason=decision.reason,
            narrative=str(story.data.get("narrative", "")),
            unresolved=[str(u) for u in story.data.get("unresolved", [])],
            produced_by="+".join(produced_by),
            influenced_by=[str(x) for x in (intent or {}).get("influenced_by", [])],
            intent=intent or {},
            owner=dict(owner_answer.data),
            alternatives=[
                {
                    "object": c.object,
                    "change_refs": c.change_refs,
                    "mechanisms": c.mechanisms,
                    "notes": c.notes,
                }
                for c in decision.alternatives
            ],
            notes=list(decision.notes) + [q for q in queries if q],
            injections=sorted({ref for a in answers for ref in a.injections}),
            as_of=as_of,
            service=service,
            mechanisms=list(claim.mechanisms) if claim else [],
            plan_request=_plan_request(
                decision,
                claim,
                kind,
                name,
                _live_paths(field_changes, claim, change_res.items),
                service,
                evidence.missing,
            ),
        )

    # ------------------------------------------------------------------------------------------------------

    def _classify_logs(self, run_id: str, logs: list[LogLine]) -> tuple[dict[str, str], Any]:
        lines = [
            LogLineIn(ref=x.ref, message=x.message, response_flags=x.response_flags, service=x.service)
            for x in logs
        ]
        if not lines:
            return {}, None
        answer = self.reasoning.classify_logs(LogClassificationRequest(run_id, lines))
        hints = {
            str(row.get("ref")): str(row.get("failure_mode", "UNKNOWN"))
            for row in answer.data.get("lines", [])
            if isinstance(row, dict) and row.get("ref")
        }
        return hints, answer

    @staticmethod
    def _logs_do_not_confirm(logs: list[LogLine], sig: Any, hints: dict[str, str]) -> str | None:
        """ET-30: failing calls logged without flags must be confirmed by their text, or support drops."""
        if sig.mode.code not in MESH_FLAGS or sig.basis != "flags":
            return None
        unflagged = [x for x in logs if from_log(x).upstream in sig.upstreams and not from_log(x).mesh_flag]
        unflagged = [x for x in unflagged if from_log(x).failed]
        if not unflagged:
            return None
        if any(hints.get(x.ref) == sig.mode.code for x in unflagged):
            return None
        return f"the log text of {', '.join(x.ref for x in unflagged)} does not confirm {sig.mode.code}"

    def _intent(self, run_id: str, decision: Any, as_of: datetime, ctx: dict[str, Any]) -> tuple[dict, Any]:
        claim = decision.claim or (decision.alternatives[0] if decision.alternatives else None)
        if claim is None:
            return {}, None
        answer = self.reasoning.judge_intent(
            IntentRequest(
                run_id=run_id,
                change_ref=claim.change_refs[0],
                message=claim.message or "",
                author_kind=claim.author_kind or "unknown",
                age_minutes=max(0.0, (as_of - claim.effective_at).total_seconds() / 60),
                emergency_pattern=self.context.emergency_pattern(run_id),
                is_emergency=claim.is_emergency,
            )
        )
        return dict(answer.data), answer

    @staticmethod
    def _span_in(s: Span) -> SpanIn:
        o = from_span(s)
        return SpanIn(
            ref=s.ref,
            service=s.service or "",
            kind=s.kind,
            peer_service=o.upstream,
            status="error" if o.failed or s.status == "ERROR" else "ok",
            response_flags=o.flag,
        )

    def _context_notes(self, ctx: dict[str, Any]) -> list[str]:
        out = []
        attempt = ctx.get("remediation_attempt")
        if isinstance(attempt, dict):
            value = attempt.get("applied_value")
            msg = (
                f"remediation at {attempt.get('at')}: {attempt.get('action')} on {attempt.get('target')} "
                f"applied value {value!r}"
            )
            bad = [f for f, rule in self.value_rules.items() if _below(value, rule)]
            if bad:
                msg += (
                    f" — invalid for {', '.join(sorted(bad))} (minimum {self.value_rules[bad[0]].get('min')})"
                )
            out.append(msg + (f" ({attempt['note']})" if attempt.get("note") else ""))
        return out


def _below(value: Any, rule: Mapping[str, float]) -> bool:
    try:
        return "min" in rule and float(value) < float(rule["min"])
    except (TypeError, ValueError):
        return False


def _live_paths(field_changes: list[Any], claim: Any, events: list[Any]) -> list[Any]:
    """The claim names fields as matched (`http[].retries.attempts`); a revert must write the exact path
    the change event recorded (`http[0].retries.attempts`), or it sets a new key and the fault stays live."""
    refs = set(claim.change_refs) if claim else set()
    exact = {normalise_field(e.field): e.field for e in events if e.ref in refs and e.field}
    return [replace(c, field=exact.get(c.field, c.field)) for c in field_changes]


def _plan_request(
    decision: Any,
    claim: Any,
    kind: str | None,
    name: str | None,
    changes: list[Any],
    service: str,
    missing: list[str],
) -> dict[str, Any]:
    """The body the UI sends to POST /incidents/{id}/plans for this attribution (plan names, section 4.11).

    Only an ATTRIBUTED cause gets a corrective plan; anything else gets `insufficient_evidence`, which the
    plan builder turns into an escalation that lists what is missing.
    """
    mechanism = plan_mechanism(decision.status, decision.cause_kind, list(claim.mechanisms) if claim else [])
    corrective = mechanism != "insufficient_evidence"
    target = f"{kind}/{name}" if corrective and kind and name else f"service/{service}"
    by_change = corrective and decision.cause_kind == "change"
    return {
        "mechanism": mechanism,
        "target": target,
        "target_service": name if by_change and name else service,
        "changes": [
            {"field": c.field, "previous": c.previous, "current": c.current} for c in changes if corrective
        ],
        "missing": [] if corrective else list(missing),
    }
