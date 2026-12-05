"""Typed agent tools (plan 4.15), framework-free.

Every call goes through the tool guard (global allowlist, then the calling agent's allowlist; write tools
need a dry run and an idempotency key) and the shared budget, and writes one trajectory step. No tool can
change an incident's status directly, approve, close or change autonomy: those stay with people and the
safety chain."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from chabagan.application.ports.remediation import RemediationCommand
from chabagan.application.usecases.decision.dispatch import field_changes
from chabagan.domain.agent import AGENT_TOOLS
from chabagan.domain.agent.flow import describe_attribution, describe_plan
from chabagan.domain.guardrails import REJECT, BudgetTracker, GuardrailDecision, InputGuard, ToolGuard
from chabagan.domain.shared.errors import DomainError

READ_TOOLS = ("evaluate_slo", "query_metrics", "query_logs", "get_trace", "list_changes", "get_revision")
PROPOSE_TOOLS = ("propose_attribution", "propose_plan", "ask_operator")
WRITE_TOOLS = ("open_revert_pr", "apply_simulated_action")
MAX_REFS = 12


class ToolRefused(Exception):
    """A guardrail stopped the call; the decision says which layer and why."""

    def __init__(self, decision: GuardrailDecision) -> None:
        super().__init__(f"{decision.layer}/{decision.guard}: {decision.reason}")
        self.decision = decision


@dataclass
class AgentDeps:
    """What the tools and specialists use. Built in entrypoints/wiring/agent.py."""

    incidents: Any
    plans: Any
    executor: Any
    telemetry: Any
    runs: Any
    indicators: Any
    attributions: Any
    impacts: Any
    attribute_cause: Any
    assess_impact: Any
    guardrails: Any
    autonomy: Any
    store: Any
    input_guard: InputGuard
    tool_guard: ToolGuard
    now: Callable[[], Any]
    mono: Callable[[], float] = time.monotonic
    reasoning_name: str = "rules"
    reasoning_model: str | None = None
    pull_requests: Any = None  # the Git PR adapter (R9): dry-run previews and the PR records
    remediation_adapter: str = "simulated_cluster"  # platform.yaml `remediation.adapter`


@dataclass
class RunContext:
    """One agent run: the incident, what the run has learned, the shared budget and the step counter."""

    run: dict[str, Any]
    tracker: BudgetTracker
    facts: dict[str, Any] = field(default_factory=dict)
    step_no: int = 0
    dry_runs: set[str] = field(default_factory=set)

    @property
    def incident_id(self) -> str:
        return str(self.run["incident_id"])

    def next_step(self) -> int:
        self.step_no += 1
        return self.step_no


def _digest(value: Any) -> str:
    return (
        "sha256:" + hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]
    )


class Toolbox:
    def __init__(self, deps: AgentDeps) -> None:
        self.d = deps
        self._tools: dict[str, Callable[[RunContext, Mapping[str, Any]], dict[str, Any]]] = {
            "evaluate_slo": self._evaluate_slo,
            "query_metrics": self._query_metrics,
            "query_logs": self._query_logs,
            "get_trace": self._get_trace,
            "list_changes": self._list_changes,
            "get_revision": self._get_revision,
            "propose_attribution": self._propose_attribution,
            "propose_plan": self._propose_plan,
            "ask_operator": self._ask_operator,
            "open_revert_pr": self._open_revert_pr,
            "apply_simulated_action": self._apply_simulated_action,
        }

    # ---------- the one door ----------

    def call(
        self, ctx: RunContext, agent: str, tool: str, args: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        args = dict(args or {})
        started = self.d.mono()
        decisions: list[GuardrailDecision] = []
        key = str(args.get("idempotency_key") or "")
        guard = self.d.tool_guard.check_call(
            tool, args, dry_run_done=key in ctx.dry_runs, agent_tools=AGENT_TOOLS.get(agent, frozenset())
        )
        decisions.append(guard)
        if guard.verdict != REJECT:
            decisions.append(ctx.tracker.tool_call())
        refused = next((d for d in decisions if d.verdict == REJECT), None)
        result: dict[str, Any]
        if refused is not None:
            result = {
                "refused": True,
                "layer": refused.layer,
                "guard": refused.guard,
                "reason": refused.reason,
            }
        else:
            try:
                result = self._tools[tool](ctx, args)
            except DomainError as err:
                result = {"error": getattr(err, "code", type(err).__name__), "message": str(err)}
            if tool in WRITE_TOOLS and args.get("dry_run") and key:
                ctx.dry_runs.add(key)
        self._record(ctx, agent, tool, args, result, decisions, started)
        if refused is not None:
            raise ToolRefused(refused)
        return result

    def _record(
        self,
        ctx: RunContext,
        agent: str,
        tool: str,
        args: Mapping[str, Any],
        result: Mapping[str, Any],
        decisions: list[GuardrailDecision],
        started: float,
    ) -> None:
        self.d.store.add_step({
            "agent_run_id": ctx.run["id"], "step_no": ctx.next_step(), "agent": agent, "node": "run_tool",
            "tool": tool, "arguments": dict(args), "input_digest": _digest(args),
            "reasoning_summary": str(result.get("why") or ""),
            "result_summary": str(
                result.get("summary") or result.get("reason") or result.get("message") or ""
            ),
            "result_refs": list(result.get("refs") or [])[:MAX_REFS],
            "guardrails": [d.as_dict() for d in decisions],
            "model": result.get("produced_by"), "fallback_from": result.get("fallback_from"),
            "duration_ms": int((self.d.mono() - started) * 1000), "tokens_in": 0, "tokens_out": 0,
            "at": str(self.d.now()),
        })  # fmt: skip

    # ---------- helpers ----------

    def _incident(self, ctx: RunContext) -> dict[str, Any]:
        return self.d.incidents.get(ctx.incident_id) or {}

    def _window(self, ctx: RunContext) -> tuple[Any, Any, Any]:
        inc = self._incident(ctx)
        run = self.d.runs.get(inc["run_id"])
        end = max(run.window_end, run.clock_at or run.window_end)
        return run, run.window_start - timedelta(hours=1), end

    def _untrusted(self, ref: str, text: str) -> tuple[str, bool]:
        return self.d.input_guard.wrap(ref, text or ""), bool(self.d.input_guard.matches(text or ""))

    # ---------- read tools ----------

    def _evaluate_slo(self, ctx: RunContext, args: Mapping[str, Any]) -> dict[str, Any]:
        inc = self._incident(ctx)
        run = self.d.runs.get(inc["run_id"])
        snap, _ = self.d.indicators.compute(
            inc["run_id"], args.get("service") or inc["service"], at=run.clock_at
        )
        decision = dict(snap.decision or {})
        hurt = bool(decision.get("page") or decision.get("fired_tiers") or decision.get("subsets"))
        sli = f"{100 * snap.sli:.2f}%" if snap.sli is not None else "no data"
        return {
            "summary": f"SLI {sli}; {decision.get('reason') or 'no tier fired'}",
            "users_hurt": hurt and not snap.no_data,
            "no_data": bool(snap.no_data),
            "sli": snap.sli,
            "decision": decision,
            "refs": [f"snapshot:{snap.id}"] if getattr(snap, "id", None) else [],
        }

    def _query_metrics(self, ctx: RunContext, args: Mapping[str, Any]) -> dict[str, Any]:
        inc = self._incident(ctx)
        res = self.d.telemetry.window_metrics(inc["run_id"], args.get("name"), args.get("labels"))
        refs = [m.ref for m in res.items if getattr(m, "ref", None)]
        return {
            "summary": f"{len(res.items)} metric samples",
            "refs": refs,
            "query": res.query,
            "gaps": res.gaps,
        }

    def _query_logs(self, ctx: RunContext, args: Mapping[str, Any]) -> dict[str, Any]:
        run, start, end = self._window(ctx)
        res = self.d.telemetry.logs(
            run.id, start, end, service=args.get("service"), contains=args.get("contains")
        )
        lines, flagged = [], []
        for line in res.items[:MAX_REFS]:
            text, bad = self._untrusted(line.ref, line.message or "")
            lines.append({"ref": line.ref, "text": text})
            if bad:
                flagged.append(line.ref)
        note = f"; injection text flagged in {', '.join(flagged)} (kept as data)" if flagged else ""
        return {"summary": f"{len(res.items)} log lines{note}", "refs": [x.ref for x in res.items],
                "lines": lines, "flagged": flagged, "query": res.query, "gaps": res.gaps}  # fmt: skip

    def _get_trace(self, ctx: RunContext, args: Mapping[str, Any]) -> dict[str, Any]:
        run, start, end = self._window(ctx)
        res = self.d.telemetry.spans(run.id, start, end, trace_id=args.get("trace_id"), errors_only=True)
        return {"summary": f"{len(res.items)} error spans", "refs": [s.ref for s in res.items],
                "query": res.query, "gaps": res.gaps}  # fmt: skip

    def _list_changes(self, ctx: RunContext, args: Mapping[str, Any]) -> dict[str, Any]:
        run, start, end = self._window(ctx)
        res = self.d.telemetry.changes(run.id, start - timedelta(days=3), end)
        flagged = [c.ref for c in res.items if self.d.input_guard.matches(c.message or "")]
        return {"summary": f"{len(res.items)} changes in the lookback", "refs": [c.ref for c in res.items],
                "flagged": flagged, "query": res.query}  # fmt: skip

    def _get_revision(self, ctx: RunContext, args: Mapping[str, Any]) -> dict[str, Any]:
        run, start, end = self._window(ctx)
        ref = str(args.get("ref") or "")
        for c in self.d.telemetry.changes(run.id, start - timedelta(days=3), end).items:
            if c.ref == ref:
                text, bad = self._untrusted(c.ref, c.message or "")
                return {"summary": f"{c.object_kind}/{c.object_name} {c.field}: {c.previous} -> {c.current}",
                        "refs": [c.ref], "message": text, "injection_flagged": bad}  # fmt: skip
        return {"summary": f"no change {ref} in this run", "refs": []}

    # ---------- propose tools ----------

    def _propose_attribution(self, ctx: RunContext, args: Mapping[str, Any]) -> dict[str, Any]:
        inc = self._incident(ctx)
        att = self.d.attributions.latest(ctx.incident_id)
        if att is None:
            self.d.attribute_cause.run(ctx.incident_id, inc["run_id"], inc["service"])
            att = self.d.attributions.latest(ctx.incident_id) or {}
        refs = [e.get("ref") for e in att.get("evidence", []) if e.get("ref")]
        return {"summary": describe_attribution(att), "decision": att.get("decision"),
                "produced_by": att.get("produced_by"), "refs": refs,
                "why": "mechanism match ranks first"}  # fmt: skip

    def _ask_operator(self, ctx: RunContext, args: Mapping[str, Any]) -> dict[str, Any]:
        question = str(args.get("question") or "").strip()
        open_q = [q for q in self.d.store.questions(ctx.incident_id) if not q.get("answer")]
        if open_q:
            return {"summary": f"question {open_q[0]['id']} is still open", "question_id": open_q[0]["id"]}
        qid = self.d.store.ask(ctx.incident_id, question, self.d.now())
        if self._incident(ctx).get("status") == "ATTRIBUTING":
            self.d.incidents.back_to_review(ctx.incident_id, question, "agent")
        return {"summary": f"asked: {question}", "question_id": qid}

    def _propose_plan(self, ctx: RunContext, args: Mapping[str, Any]) -> dict[str, Any]:
        req = dict(args.get("plan_request") or {})
        changes = [(c["field"], c.get("previous"), c.get("current")) for c in req.get("changes", [])]
        plan = self.d.plans.propose(
            ctx.incident_id, mechanism=req["mechanism"], target=req["target"],
            target_service=req.get("target_service"), changes=changes, missing=req.get("missing") or [],
            remediation_adapter=str(req.get("remediation_adapter") or self.d.remediation_adapter),
            actor="agent", role="agent",
        )  # fmt: skip
        primary = plan.primary
        holds = [f"{v.guard}: {v.reason}" for v in primary.verdicts if v.outcome != "pass"]
        summary = describe_plan(plan.id, plan.status, primary.type, primary.target, primary.decision,
                                [v.reason for v in primary.verdicts if v.outcome != "pass"])  # fmt: skip
        return {"summary": summary,
                "plan_id": plan.id, "status": plan.status, "decision": primary.decision,
                "holds": holds, "refs": [plan.id]}  # fmt: skip

    # ---------- write tools ----------

    def _action(self, ctx: RunContext, action_id: str) -> Any:
        plan = next(
            (p for p in reversed(self.d.plans.for_incident(ctx.incident_id)) if p.action(action_id)), None
        )
        return plan.action(action_id) if plan else None

    def _open_revert_pr(self, ctx: RunContext, args: Mapping[str, Any]) -> dict[str, Any]:
        """A field-level revert as a Git pull request (R9). The dry run reads what Git has now and shows
        what the PR would set; the real call goes through the action executor like any action (approval,
        safety chain, idempotency), and the dispatcher opens, checks, merges and syncs the PR."""
        action_id = str(args["action_id"])
        action = self._action(ctx, action_id)
        if action is None:
            return {"summary": f"no action {action_id} on this incident", "refs": []}
        if action.type != "open_revert_pr":
            return {"summary": f"{action_id} is {action.type}, not a Git revert; use apply_simulated_action",
                    "refs": [action_id]}  # fmt: skip
        if self.d.pull_requests is None:
            return {"summary": "no Git pull-request adapter is wired; nothing was changed",
                    "available": False, "refs": [action_id]}  # fmt: skip
        run_id = str(self._incident(ctx)["run_id"])
        key = str(args["idempotency_key"])
        if args.get("dry_run"):
            preview = []
            for f, value in field_changes(action):
                cmd = RemediationCommand(run_id, action_id, f"{key}:{f}", action.type, action.target, f,
                                         None, value, dry_run=True)  # fmt: skip
                r = self.d.pull_requests.dry_run(cmd)
                preview.append({"field": f, "git_now": r.before, "pr_sets": value})
            text = "; ".join(
                f"{p['field'].rsplit('.', 1)[-1]} {p['git_now']} -> {p['pr_sets']}" for p in preview
            )
            return {"summary": f"dry run: one PR per field on {action.target}: {text}", "preview": preview,
                    "refs": [action_id], "dry_run": True}  # fmt: skip
        out = self._execute(ctx, action_id, key)
        prs = [p for p in self.d.pull_requests.pull_requests(run_id) if p.action_id == action_id]
        if prs:
            out["pull_requests"] = [
                {"id": p.id, "status": p.status, "field": p.field, "sync_due_at": str(p.sync_due_at or "")}
                for p in prs
            ]
            out["summary"] += "; " + ", ".join(f"{p.id} {p.status}" for p in prs)
            out["refs"] = [action_id, *(p.id for p in prs)]
        else:
            out["summary"] += "; the dispatcher opens the PR"
        return out

    def _apply_simulated_action(self, ctx: RunContext, args: Mapping[str, Any]) -> dict[str, Any]:
        action_id = str(args["action_id"])
        action = self._action(ctx, action_id)
        if action is None:
            return {"summary": f"no action {action_id} on this incident", "refs": []}
        if args.get("dry_run"):
            return {"summary": f"dry run: {action.type} on {action.target} with {action.params}",
                    "refs": [action_id], "dry_run": True}  # fmt: skip
        return self._execute(ctx, action_id, str(args["idempotency_key"]))

    def _execute(self, ctx: RunContext, action_id: str, key: str) -> dict[str, Any]:
        out = self.d.executor.execute(
            ctx.incident_id, action_id, key, actor="agent", role="agent",
            body={"action_id": action_id},
        )  # fmt: skip
        body = dict(out.body)
        return {"summary": f"{out.status_code} {body.get('status')} {body.get('execution_id')}",
                "status_code": out.status_code, "execution": body, "refs": [action_id]}  # fmt: skip
