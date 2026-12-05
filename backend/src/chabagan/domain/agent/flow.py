"""The agent's flow as a graph (judges after CP2: "show the agent flow, parent to child, sometimes back").

Two views, both derived from code so the picture can never disagree with what the code allows:

* the **map**: every move ALLOWED_MOVES permits, drawn from the node that produces a situation to the node
  the supervisor may send the work to next (e.g. verifier --not_recovered--> planner);
* the **path**: what the agent actually did on one incident, every run in order, built from the stored
  route decisions. A refused AI suggestion stays visible next to the move the code used instead.

Every move is decided by the supervisor (hub and spokes); the graph draws the specialist-to-specialist
handover so a reader sees the work flow, and names the supervisor once as the hub.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from chabagan.domain.agent.routing import AGENT_TOOLS, ALLOWED_MOVES, END_MOVES, SPECIALISTS

START = "start"
HUB = "supervisor"

# Pipeline order: a move to an earlier stage is drawn as a backward arrow.
STAGE = {name: i for i, name in enumerate(SPECIALISTS)}

# Which node's work produces each situation the supervisor looks at. "start" is the beginning of a run
# (the incident's state when the run began); waiting_human is a human finishing their part.
SITUATION_FROM: dict[str, tuple[str, ...]] = {
    "new": (START,),
    "users_fine": ("triage",),
    "users_hurt": ("triage",),
    "investigated": ("investigator",),
    "cause_found": ("attribution", "waiting_human"),
    "cause_missing": ("attribution",),
    "impact_known": ("impact",),
    "plan_allowed": ("planner", "waiting_human"),
    "plan_held": ("planner",),
    "plan_refused": ("planner",),
    "acted": ("executor",),
    "verifying": ("verifier",),
    "not_recovered": ("verifier", "waiting_human"),
    "recovered": ("verifier", "waiting_human"),
    "learned": ("learner",),
    "escalated": (START,),
    "taken_over": (START,),
}

LABELS = {
    START: "Incident detected",
    HUB: "Supervisor",
    "triage": "Triage",
    "investigator": "Investigator",
    "attribution": "Attribution",
    "impact": "Impact",
    "planner": "Planner",
    "executor": "Executor",
    "verifier": "Verifier",
    "learner": "Learner",
    "waiting_human": "Waiting for a human",
    "escalate": "Escalated to a human",
    "done": "Done",
    "stop": "Stopped",
}

# One plain sentence per node, for beginners.
EXPLAIN = {
    START: "The detector saw users being hurt and opened an incident; the agent starts here.",
    HUB: "Decides every next step. The AI may suggest a move; code allows only moves in the rule table.",
    "triage": "Checks whether real users are hurt (the SLO), or whether this can be closed.",
    "investigator": "Reads logs, traces, metrics and recent changes for evidence.",
    "attribution": "Names the change that caused it, citing evidence, or declines and asks a human.",
    "impact": "Works out who is affected and how badly (blast radius and severity).",
    "planner": "Proposes the safest fix from the recovery ladder; the safety chain checks it.",
    "executor": "Applies the approved fix (simulated cluster or a revert pull request).",
    "verifier": "Checks that users recovered, not just that the action succeeded.",
    "learner": "Records what happened so the next incident is handled better.",
    "waiting_human": "Paused: a person has to decide before the agent continues.",
    "escalate": "Handed to a human because the agent must not act on its own here.",
    "done": "Finished: users recovered or nothing needed doing.",
    "stop": "Stopped early: kill switch, budget limit, or a human took over.",
}

# What the human is being asked for, by incident status (shown on the waiting node).
HUMAN_ASK = {
    "AWAITING_APPROVAL": "Approve or reject the fix plan.",
    "NEEDS_REVIEW": "Answer the agent's question about the cause, or confirm a cause yourself.",
    "ATTRIBUTED": "Confirm the cause, then let the agent plan a fix.",
    "PLANNING": "Create or approve a fix plan.",
    "EXECUTING": "Nothing yet: the worker is applying the fix and the verifier is watching users.",
    "VERIFYING": "Nothing yet: the verifier is waiting to see users recover.",
    "ESCALATED": "Take the incident over; the agent will not act on it alone.",
    "RESOLVED": "Close the incident.",
}

STOPPED_RUN = {"killed", "stopped_budget", "stopped", "taken_over"}

GENERIC_LEAF = {"attempts", "version", "timeout", "enabled", "value"}


def short_field(field: str) -> str:
    """Short setting name: ...tcp.maxConnections -> maxConnections, ...retries.attempts kept whole."""
    parts = [p for p in str(field or "").split(".") if p]
    if not parts:
        return str(field or "")
    if parts[-1] in GENERIC_LEAF and len(parts) > 1:
        return ".".join(parts[-2:])
    return parts[-1]


def describe_attribution(att: Mapping[str, Any]) -> str:
    """One plain line for an attribution: the object and exactly which settings changed, or why none."""
    decision = str(att.get("decision") or "")
    if decision != "ATTRIBUTED" or not att.get("object_name"):
        why = str(att.get("reason") or att.get("narrative") or "no change explains the failure").strip()
        return f"no cause named: {why}"[:220]
    obj = f"{att.get('object_kind')}/{att.get('object_name')}"
    changes = [
        f"{short_field(c.get('field', ''))} {c.get('previous')} → {c.get('current')}"
        for c in (att.get("changes") or [])[:3]
        if isinstance(c, Mapping)
    ]
    return f"cause: {obj}" + (f" ({', '.join(changes)})" if changes else "")


def describe_plan(
    plan_id: str, status: str, action: str, target: str, decision: str, holds: Sequence[str] = ()
) -> str:
    """One plain line for a plan: the first action, the safety chain's decision and why it was held."""
    line = f"{plan_id}: {action.replace('_', ' ')} on {target} → {decision}"
    if decision == "hold" and status == "awaiting_approval":
        line += " (needs a named human)"
    if holds:
        line += ": " + "; ".join(h[:90] for h in holds[:2])
    return line


SYSTEM_ROLES = {"agent", "system", ""}


def _who(event: Mapping[str, Any]) -> str:
    return "worker" if str(event.get("role") or "") in SYSTEM_ROLES else "human"


def _event_moves(prev: str, e: Mapping[str, Any]) -> list[tuple[str, str, str, str, str]]:
    """Moves a human or the worker made between two agent runs: (from, to, situation, reason, by)."""
    kind = str(e.get("event_type") or "")
    actor = str(e.get("actor") or "someone")
    note = str(e.get("note") or "").strip()
    who = _who(e)
    by = f"{actor} ({e.get('role')})" if who == "human" else actor
    detail = str(e.get("detail") or "").strip()  # what was produced (cause, plan), added by the caller
    tail = f": {detail or note}" if (detail or note) else ""
    if kind == "cause_attributed":
        return [(prev, "attribution", "cause_found", detail or f"{by} named the cause{tail}", who)]
    if kind == "cause_declined":
        return [
            (prev, "attribution", "cause_missing", f"{by} could not name a cause{tail}", who),
            ("attribution", "waiting_human", "cause_missing", "a human must review the cause", who),
        ]
    if kind in ("attribution_confirmed", "attribution_corrected"):
        verb = "confirmed" if kind == "attribution_confirmed" else "corrected"
        return [(prev, "attribution", "cause_found", f"{by} {verb} the cause{tail}", who)]
    if kind == "impact_assessed":
        return [(prev, "impact", "impact_known", detail or f"{by} assessed who is affected{tail}", who)]
    if kind == "approval_granted":
        return [(prev, "executor", "approved", f"{by} approved the plan; the worker applies it", who)]
    if kind == "approval_rejected":
        return [(prev, "planner", "rejected", f"{by} rejected the plan{tail}", who)]
    if kind == "approval_timed_out":
        return [(prev, "escalate", "approval_timed_out", f"nobody approved in time{tail}", "worker")]
    if kind == "approval_requested":
        return [(prev, "waiting_human", "plan_held", f"the plan waits for a named human{tail}", who)]
    if kind == "verification_failed":
        moves = (
            []
            if prev == "verifier"
            else [(prev, "verifier", "acted", "the verifier loop measured users after the fix", "worker")]
        )
        replan = f"users did not recover{tail}; re-planned without repeating the step"
        return [*moves, ("verifier", "planner", "not_recovered", replan, "worker")]
    if kind == "recovery_verified":
        if prev == "verifier":
            return []
        return [(prev, "verifier", "recovered", f"users recovered{tail}", "worker")]
    if kind == "incident_escalated":
        return [(prev, "escalate", "escalated", f"escalated by {by}{tail}", who)]
    return []


def _kind(node: str) -> str:
    if node in SPECIALISTS:
        return "specialist"
    if node == START:
        return "start"
    if node == "waiting_human":
        return "human"
    return "end"


def node_list() -> list[dict[str, Any]]:
    names = [START, HUB, *SPECIALISTS, *END_MOVES]
    return [
        {
            "id": n,
            "kind": "hub" if n == HUB else _kind(n),
            "label": LABELS.get(n, n),
            "explain": EXPLAIN.get(n, ""),
            "stage": STAGE.get(n),
            "tools": sorted(AGENT_TOOLS.get(n, ())),
        }
        for n in names
    ]


def direction(source: str, target: str) -> str:
    """forward, backward (to an earlier stage), loop (same node again) or end."""
    if target not in STAGE:
        return "end"
    if target == source:
        return "loop"
    if source in STAGE and STAGE[target] < STAGE[source]:
        return "backward"
    return "forward"


def edge_list() -> list[dict[str, Any]]:
    """Every allowed move, merged per (from, to); `default` marks the move used when the AI suggests none."""
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for sit, moves in ALLOWED_MOVES.items():
        for source in SITUATION_FROM.get(sit, (START,)):
            for i, target in enumerate(moves):
                e = merged.setdefault(
                    (source, target),
                    {
                        "from": source,
                        "to": target,
                        "situations": [],
                        "default": False,
                        "direction": direction(source, target),
                    },
                )
                if sit not in e["situations"]:
                    e["situations"].append(sit)
                e["default"] = e["default"] or i == 0
    return list(merged.values())


def _step_view(s: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "step_no": s.get("step_no"),
        "node": s.get("node"),
        "tool": s.get("tool"),
        "arguments": s.get("arguments") or {},
        "result": s.get("result_summary") or "",
        "refs": list(s.get("result_refs") or []),
        "guardrails": list(s.get("guardrails") or []),
        "model": s.get("model"),
        "duration_ms": s.get("duration_ms") or 0,
        "tokens_in": s.get("tokens_in") or 0,
        "tokens_out": s.get("tokens_out") or 0,
    }


def _entry(n: int, run_id: str | None, source: str, target: str, **kw: Any) -> dict[str, Any]:
    d = direction(source, target)
    return {
        "step": n,
        "run_id": run_id,
        "from": source,
        "to": target,
        "situation": kw.get("situation"),
        "suggested": kw.get("suggested"),
        "allowed": kw.get("allowed", True),
        "reason": kw.get("reason", ""),
        "direction": d,
        "backward": d == "backward",
        "at": kw.get("at"),
        "did": kw.get("did", []),
        "by": kw.get("by", "agent"),
        "synthetic": kw.get("synthetic", False),
    }


def build_path(
    runs: Sequence[Mapping[str, Any]],
    routes: Mapping[str, Sequence[Mapping[str, Any]]],
    steps: Mapping[str, Sequence[Mapping[str, Any]]],
    events: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Every move on one incident, in order, numbered from 1, as one chain (each `from` is the last `to`).

    Agent moves come from the stored route decisions. Between two runs, a human (approval) or the
    worker (verifier loop, timeouts) may have moved the incident on; those come from the incident
    history (`events`, placed by the history positions each run records) and are marked `by`.
    A run that ended early (kill switch, budget, take over) gets a final move to `stop`.
    """
    path: list[dict[str, Any]] = []
    prev = START

    def gap(after: int | None, upto: int | None) -> None:
        nonlocal prev
        if after is None:
            return
        for e in sorted(events, key=lambda e: int(e.get("seq") or 0)):
            seq = int(e.get("seq") or 0)
            if seq <= after or (upto is not None and seq > upto):
                continue
            for source, target, sit, reason, who in _event_moves(prev, e):
                path.append(_entry(len(path) + 1, None, source, target, situation=sit, reason=reason,
                                   at=e.get("at"), by=who, synthetic=True))  # fmt: skip
                prev = target

    last_end: int | None = 0  # what the worker did before the first agent run counts too
    for run in sorted(runs, key=lambda r: (str(r.get("started_at") or ""), str(r.get("id")))):
        run_id = str(run["id"])
        start = run.get("history_seq_start")
        gap(last_end if start is not None else None, start)
        decisions = list(routes.get(run_id, ()))
        run_steps = list(steps.get(run_id, ()))
        for i, d in enumerate(decisions):
            target = str(d["chosen"])
            upto = decisions[i + 1]["step_no"] if i + 1 < len(decisions) else None
            did = [
                _step_view(s)
                for s in run_steps
                if s["step_no"] > d["step_no"] and (upto is None or s["step_no"] < upto)
            ]
            path.append(_entry(len(path) + 1, run_id, prev, target, situation=d.get("situation"),
                               suggested=d.get("suggested"), allowed=bool(d.get("allowed", True)),
                               reason=d.get("reason") or "", at=d.get("at"), did=did))  # fmt: skip
            prev = target
        status = str(run.get("status") or "")
        if status in STOPPED_RUN and prev not in END_MOVES:
            path.append(_entry(len(path) + 1, run_id, prev, "stop", situation=status,
                               reason=str(run.get("stop_reason") or status), at=run.get("ended_at"),
                               synthetic=True))  # fmt: skip
            prev = "stop"
        last_end = run.get("history_seq_end")
    gap(last_end, None)
    return path


def graph(
    runs: Sequence[Mapping[str, Any]] = (),
    routes: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    steps: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    incident_status: str | None = None,
    events: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """The whole picture for the UI: map + path + runs + where the agent is now."""
    path = build_path(runs, routes or {}, steps or {}, events)
    ordered = sorted(runs, key=lambda r: (str(r.get("started_at") or ""), str(r.get("id"))))
    latest = ordered[-1] if ordered else None
    current = path[-1]["to"] if path else None
    running = bool(latest and latest.get("status") == "running")
    return {
        "hub": HUB,
        "nodes": node_list(),
        "edges": edge_list(),
        "path": path,
        "runs": [
            {
                k: r.get(k)
                for k in (
                    "id",
                    "status",
                    "end_status",
                    "runtime",
                    "autonomy_level",
                    "started_at",
                    "ended_at",
                    "stop_reason",
                    "steps",
                    "tool_calls",
                )
            }
            for r in ordered
        ],
        "current": current,
        "running": running,
        "incident_status": incident_status,
        "human_ask": HUMAN_ASK.get(incident_status or "") if current == "waiting_human" else None,
    }
