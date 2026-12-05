"""Multi-agent core (R15, plan 4.15): one supervisor and eight specialists, framework-free.

Each supervisor turn: (a) kill switch, take-over and budget checks; (b) read the incident status and what
this run learned; (c) the AI may suggest the next agent (optional); (d) code allows it only from
ALLOWED_MOVES, otherwise the default move is used and the refusal is recorded; (e) run that specialist,
or end the run (waiting for a human, escalated, done, stopped). Every supervisor decision is an
`agent_route_decisions` row; every node and tool call is an `agent_steps` row.

The sequential runtime loops `supervise` -> `run_specialist` here; the LangGraph runtime
(adapters/agent_langgraph) drives the same two methods as graph nodes, so both reach the same state.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

from chabagan.application.agent.toolbox import AgentDeps, RunContext, Toolbox, ToolRefused
from chabagan.domain.agent import ALLOWED_MOVES, SPECIALISTS, RouteDecision, choose, situation
from chabagan.domain.guardrails import REJECT
from chabagan.domain.shared.errors import DomainError, InvalidTransition, NotFound

Suggester = Callable[[str, Sequence[str], dict[str, Any]], str | None]
PlanSource = Callable[[RunContext, dict[str, Any]], str]  # returns the model's raw plan proposal text
FINAL = ("done", "escalated", "killed", "stopped_budget", "taken_over", "stopped")


class AgentCore:
    def __init__(
        self,
        deps: AgentDeps,
        *,
        ai_suggest: bool = False,
        suggest: Suggester | None = None,
        plan_source: PlanSource | None = None,
    ) -> None:
        self.d = deps
        self.tools = Toolbox(deps)
        self.ai_suggest = ai_suggest
        self.suggest = suggest
        self.plan_source = plan_source or rules_plan

    # ---------- run lifecycle ----------

    def begin(self, incident_id: str, *, runtime: str, max_steps: int | None = None) -> RunContext:
        incident = self.d.incidents.get(incident_id)
        if incident is None:
            raise NotFound("incident", incident_id)
        owner = self.d.store.owner(incident_id)
        if owner:
            raise InvalidTransition(current=f"taken over by {owner}", attempted="agent run")
        tracker = self.d.guardrails.new_tracker()
        if max_steps is not None:
            tracker.budget = type(tracker.budget)(**{**tracker.budget.__dict__, "max_agent_steps": max_steps})
        level = self.d.autonomy.level("set_field", incident.get("autonomy_override"))
        run = {
            "id": self.d.store.next_run_id(), "incident_id": incident_id, "runtime": runtime,
            # routing, planning and verification are rules; only attribution asks the AI chain
            "reasoning_adapter": "rules", "model": None,
            "attribution_ai": {"chain_head": self.d.reasoning_name, "model": self.d.reasoning_model},
            "autonomy_level": str(getattr(level, "value", level)), "status": "running",
            "started_at": str(self.d.now()), "ended_at": None, "steps": 0, "tool_calls": 0,
            "tokens_in": 0, "tokens_out": 0, "wall_ms": 0, "stop_reason": None,
            "budget": dict(tracker.budget.__dict__), "ai_suggest": self.ai_suggest,
            # where this run sits in the incident history: events between two runs were done by a
            # human or the worker (approval, verifier loop), and the flow graph shows them in order
            "history_seq_start": self._history_seq(incident_id), "history_seq_end": None,
        }  # fmt: skip
        self.d.store.save_run(run)
        return RunContext(run=run, tracker=tracker, facts=self._known_facts(incident_id))

    def supervise(self, ctx: RunContext) -> str | None:
        """One supervisor turn. Returns the specialist to run next, or None when the run has ended."""
        if ctx.run["status"] in FINAL or ctx.run["status"] == "waiting_human":
            return None
        if self.d.autonomy.kill_switch:
            return self._finish(ctx, "killed", "kill switch is on: every action drops to L0")
        if self.d.store.owner(ctx.incident_id):
            ctx.facts["taken_over"] = True
        step = ctx.tracker.step()
        if step.verdict == REJECT:
            self._escalate(ctx, f"budget guardrail: {step.reason}; trajectory kept for review")
            return self._finish(ctx, "stopped_budget", step.reason)
        incident = self.d.incidents.get(ctx.incident_id) or {}
        sit = situation(str(incident.get("status")), ctx.facts)
        suggested = None
        if self.ai_suggest and self.suggest is not None:
            suggested = self.suggest(sit, ALLOWED_MOVES.get(sit, ("stop",)), dict(ctx.facts))
        decision = choose(sit, suggested)
        self._route(ctx, decision)
        if decision.chosen in SPECIALISTS:
            return decision.chosen
        return self._end_move(ctx, decision, incident)

    def run_specialist(self, ctx: RunContext, name: str) -> None:
        step = ctx.tracker.step()
        if step.verdict == REJECT:
            self._escalate(ctx, f"budget guardrail: {step.reason}; trajectory kept for review")
            self._finish(ctx, "stopped_budget", step.reason)
            return
        try:
            getattr(self, f"_{name}")(ctx)
        except ToolRefused as refused:
            ctx.facts[f"{name}_refused"] = refused.decision.reason
        except DomainError as err:
            ctx.facts[f"{name}_error"] = str(err)
            self._step(ctx, name, "error", f"{getattr(err, 'code', type(err).__name__)}: {err}")
        self._save(ctx)

    def result(self, ctx: RunContext) -> dict[str, Any]:
        self._save(ctx)
        return dict(ctx.run)

    def run_sequential(self, incident_id: str, *, max_steps: int | None = None) -> dict[str, Any]:
        ctx = self.begin(incident_id, runtime="sequential", max_steps=max_steps)
        while (nxt := self.supervise(ctx)) is not None:
            self.run_specialist(ctx, nxt)
        return self.result(ctx)

    # ---------- the eight specialists ----------

    def _triage(self, ctx: RunContext) -> None:
        r = self.tools.call(ctx, "triage", "evaluate_slo")
        incident = self.d.incidents.get(ctx.incident_id) or {}
        ctx.facts["triaged"] = True
        ctx.facts["users_hurt"] = bool(r.get("users_hurt")) or incident.get("severity") in ("SEV-1", "SEV-2")

    def _investigator(self, ctx: RunContext) -> None:
        refs: dict[str, list[str]] = {}
        for tool in ("query_metrics", "query_logs", "get_trace", "list_changes"):
            refs[tool] = list(self.tools.call(ctx, "investigator", tool).get("refs") or [])
        ctx.facts["investigations"] = int(ctx.facts.get("investigations", 0)) + 1
        complete = all(refs[t] for t in ("query_metrics", "query_logs", "get_trace"))
        # reflect (code): metric + log + span found, or a second pass already done -> hand over
        ctx.facts["investigated"] = complete or ctx.facts["investigations"] >= 2
        found = "metric, log and span found" if complete else "evidence incomplete; gaps recorded"
        self._step(ctx, "investigator", "reflect", found)

    def _attribution(self, ctx: RunContext) -> None:
        r = self.tools.call(ctx, "attribution", "propose_attribution")
        if r.get("decision") not in (None, "ATTRIBUTED"):
            att = self.d.attributions.latest(ctx.incident_id) or {}
            missing = att.get("missing") or att.get("unresolved") or ["what changed on the failing path"]
            question = f"The evidence is not enough to name a cause. Can you tell us: {missing[0]}?"
            self.tools.call(ctx, "attribution", "ask_operator", {"question": question})

    def _impact(self, ctx: RunContext) -> None:
        self.tools.call(ctx, "impact", "evaluate_slo")
        if self.d.impacts.latest(ctx.incident_id) is None:
            self.d.assess_impact.run(ctx.incident_id)
        ctx.facts["impact_known"] = True
        self._step(ctx, "impact", "severity", _impact_line(self.d.impacts.latest(ctx.incident_id) or {}))

    def _planner(self, ctx: RunContext) -> None:
        att = self.d.attributions.latest(ctx.incident_id) or {}
        raw = self.plan_source(ctx, att)
        outcome = self.d.guardrails.check_proposal(
            ctx.incident_id, raw, tracker=ctx.tracker, source="planner", agent_run_id=ctx.run["id"]
        )
        self._step(ctx, "planner", "output_guard", _verdict(outcome), guardrails=outcome.decisions)
        if not outcome.allowed:
            rejected = outcome.rejected_by
            ctx.facts["planner_rejections"] = int(ctx.facts.get("planner_rejections", 0)) + 1
            if rejected is not None and rejected.layer == "budget":
                self._finish(ctx, "stopped_budget", rejected.reason)
            return
        status = (self.d.incidents.get(ctx.incident_id) or {}).get("status")
        if status == "PLANNING":
            plan = self.d.plans.replan(
                ctx.incident_id, symptom_persists=False, reason="agent re-plan", actor="agent"
            )
            summary = f"{plan.id} {plan.status}" if plan else "nothing untried: escalated"
            self._step(ctx, "planner", "replan", summary)
        else:
            r = self.tools.call(
                ctx, "planner", "propose_plan", {"plan_request": att.get("plan_request") or {}}
            )
            if r.get("decision") == "refuse":
                ctx.facts["refused_now"] = True
        ctx.facts["verification_failed"] = False
        self._refresh(ctx)

    def _executor(self, ctx: RunContext) -> None:
        action = self._approved_action(ctx)
        if action is None:
            done = self.d.executor.executions(ctx.incident_id)
            ctx.facts["executed"] = bool(done)
            summary = (
                "already dispatched without approval (L3): "
                + ", ".join(f"{e.id} {e.action_id} ({e.status})" for e in done)
                if done
                else "no approved action and nothing dispatched"
            )
            self._step(ctx, "executor", "check_approval", summary)
            if not done:
                self._finish(ctx, "waiting_human", "no approved action to execute")
            return
        key = f"agent-{action.id}"
        tool = "open_revert_pr" if action.type == "open_revert_pr" else "apply_simulated_action"
        self.tools.call(ctx, "executor", tool,
                        {"action_id": action.id, "idempotency_key": key, "dry_run": True})  # fmt: skip
        self.tools.call(ctx, "executor", tool,
                        {"action_id": action.id, "idempotency_key": key, "dry_run": False})  # fmt: skip
        ctx.facts["executed"] = True
        ctx.tracker.action()

    def _verifier(self, ctx: RunContext) -> None:
        r = self.tools.call(ctx, "verifier", "evaluate_slo")
        ctx.facts["verified_once"] = True
        status = (self.d.incidents.get(ctx.incident_id) or {}).get("status")
        if status == "PLANNING":
            ctx.facts["verification_failed"] = True
        verdict = "users recovered" if not r.get("users_hurt") else "SLI not recovered yet"
        self._step(ctx, "verifier", "critic", f"{verdict}; status {status}")

    def _learner(self, ctx: RunContext) -> None:
        history = self.d.incidents.history(ctx.incident_id)
        kinds = [e.event_type.value for e in history]
        summary = (
            f"timeline of {len(kinds)} events; actions executed {kinds.count('action_executed')}, "
            f"replays {kinds.count('action_replayed')}, "
            f"guardrail rejections {kinds.count('guardrail_rejected')}"
        )
        ctx.facts["learned"] = True
        self._step(ctx, "learner", "review", summary)

    # ---------- helpers ----------

    def _known_facts(self, incident_id: str) -> dict[str, Any]:
        """Resume after a human decision: start from what the store already says about the incident."""
        facts: dict[str, Any] = {}
        if self.d.impacts.latest(incident_id) is not None:
            facts.update(triaged=True, users_hurt=True, investigated=True, impact_known=True)
        elif self.d.attributions.latest(incident_id) is not None:
            facts.update(triaged=True, users_hurt=True, investigated=True)
        self._refresh_into(incident_id, facts)
        return facts

    def _refresh(self, ctx: RunContext) -> None:
        self._refresh_into(ctx.incident_id, ctx.facts)

    def _refresh_into(self, incident_id: str, facts: dict[str, Any]) -> None:
        plans = self.d.plans.for_incident(incident_id)
        latest = plans[-1] if plans else None
        facts["approved"] = bool(latest and any(a.status == "approved" for a in latest.actions))

    def _approved_action(self, ctx: RunContext) -> Any:
        plans = self.d.plans.for_incident(ctx.incident_id)
        done = {e.action_id for e in self.d.executor.executions(ctx.incident_id)}
        for plan in reversed(plans):
            for action in sorted(plan.actions, key=lambda a: a.order):
                if action.id in done:
                    continue  # already dispatched (L3, or an earlier run): never a second effect
                # a named human's approval marks the plan approved; its allowed primary action runs
                approved_primary = (
                    plan.status == "approved" and action.id == plan.primary.id and action.decision == "allow"
                )
                if action.status == "approved" or approved_primary:
                    return action
        return None

    def _end_move(self, ctx: RunContext, decision: RouteDecision, incident: dict[str, Any]) -> None:
        sit = decision.situation
        if decision.chosen == "waiting_human":
            reason = {
                "plan_held": "the plan waits for a named human to approve the exact action",
                "cause_missing": "the agent asked the operator one question",
                "verifying": "the fix runs; the verifier loop checks recovery over the hold period",
            }.get(sit, "waiting for a human")
            return self._finish(ctx, "waiting_human", reason)
        if decision.chosen == "escalate":
            self._escalate(ctx, f"agent: {sit}")
            return self._finish(ctx, "escalated", f"escalated after {sit}")
        if decision.chosen == "stop":
            return self._finish(ctx, "taken_over", "a human took over this incident")
        return self._finish(ctx, "done", f"done after {sit}")

    def _escalate(self, ctx: RunContext, reason: str) -> None:
        if (self.d.incidents.get(ctx.incident_id) or {}).get("status") == "ESCALATED":
            return
        try:
            self.d.incidents.escalate(ctx.incident_id, reason, "agent")
        except DomainError as err:
            self._step(ctx, "supervisor", "escalate", f"could not escalate from the current status: {err}")

    def _finish(self, ctx: RunContext, status: str, reason: str) -> None:
        end_status = (self.d.incidents.get(ctx.incident_id) or {}).get("status")
        ctx.run.update(status=status, stop_reason=reason, ended_at=str(self.d.now()), end_status=end_status)
        self._save(ctx)
        return None

    def _save(self, ctx: RunContext) -> None:
        t = ctx.tracker
        ctx.run.update(steps=t.steps, tool_calls=t.tool_calls, tokens_in=t.tokens,
                       wall_ms=int((self.d.mono() - float(t.started_at or 0)) * 1000),
                       history_seq_end=self._history_seq(ctx.incident_id))  # fmt: skip
        self.d.store.save_run(ctx.run)

    def _history_seq(self, incident_id: str) -> int:
        """The incident history's last sequence number (0 when it cannot be read)."""
        try:
            return max((int(e.seq) for e in self.d.incidents.history(incident_id)), default=0)
        except (AttributeError, DomainError):
            return 0

    def _route(self, ctx: RunContext, decision: RouteDecision) -> None:
        self.d.store.add_route({"agent_run_id": ctx.run["id"], "step_no": ctx.next_step(),
                                **decision.as_dict(), "at": str(self.d.now())})  # fmt: skip

    def _step(self, ctx: RunContext, agent: str, node: str, summary: str, guardrails: Any = ()) -> None:
        self.d.store.add_step({
            "agent_run_id": ctx.run["id"], "step_no": ctx.next_step(), "agent": agent, "node": node,
            "tool": None, "arguments": {}, "input_digest": None, "reasoning_summary": "",
            "result_summary": summary, "result_refs": [],
            "guardrails": [g.as_dict() for g in guardrails], "model": None,
            "fallback_from": None, "duration_ms": 0, "tokens_in": 0, "tokens_out": 0, "at": str(self.d.now()),
        })  # fmt: skip


def _impact_line(record: dict[str, Any]) -> str:
    """Severity and how many user requests failed, in one line."""
    sev = record.get("severity") or {}
    imp = record.get("impact") or {}
    level = sev.get("level") if isinstance(sev, dict) else None
    total, bad = imp.get("user_visible_requests"), imp.get("user_visible_errors")
    if isinstance(total, int) and isinstance(bad, int) and total:
        line = f"{bad:,} of {total:,} user requests failed ({bad / total:.1%})"
        return f"{level}: {line}" if level else line
    return f"{level}: {sev.get('reason', '')}".strip(": ") if level else "impact assessed"


def rules_plan(ctx: RunContext, attribution: dict[str, Any]) -> str:
    """The deterministic planner's proposal: the attribution's plan request, citing its evidence."""
    req = attribution.get("plan_request") or {}
    return json.dumps({
        "action": "propose_plan", "target": req.get("target") or "unknown",
        "mechanism": req.get("mechanism"),
        "evidence": [e.get("ref") for e in attribution.get("evidence", []) if e.get("ref")],
    })  # fmt: skip


def _verdict(outcome: Any) -> str:
    rejected = outcome.rejected_by
    if rejected is None:
        return "proposal passed output, tool, policy and budget layers"
    return f"rejected by the {rejected.layer} layer ({rejected.guard}): {rejected.reason}"
