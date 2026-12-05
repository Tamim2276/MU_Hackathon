"""GET /agent/graph (final_moment_plan C1): the map is ALLOWED_MOVES; the path is what the agent did."""

from __future__ import annotations

from fastapi.testclient import TestClient

from chabagan.adapters.agent_sequential.runtime import SequentialRuntime
from chabagan.application.agent.supervisor import AgentCore
from chabagan.domain.agent import flow
from chabagan.domain.agent.routing import ALLOWED_MOVES, END_MOVES, SPECIALISTS
from chabagan.entrypoints.api.app import create_app
from tests.unit.agent.test_agent import SRE, _detected

PLATFORM = {"X-Actor": "demo-platform", "X-Role": "platform_engineer"}


def _graph(c, inc: str | None = None) -> dict:
    client = TestClient(create_app(container=c))
    url = "/agent/graph" + (f"?incident_id={inc}" if inc else "")
    res = client.get(url)
    assert res.status_code == 200, res.text
    return res.json()


def test_the_map_is_exactly_the_allowed_moves_and_names_every_node() -> None:
    body = flow.graph()
    ids = {n["id"] for n in body["nodes"]}
    assert {"start", "supervisor", *SPECIALISTS, *END_MOVES} == ids
    drawn = {(e["to"], s) for e in body["edges"] for s in e["situations"]}
    allowed = {(m, s) for s, moves in ALLOWED_MOVES.items() for m in moves}
    assert drawn == allowed  # nothing invented, nothing left out
    back = {(e["from"], e["to"]) for e in body["edges"] if e["direction"] == "backward"}
    assert ("verifier", "planner") in back  # re-plan when users did not recover
    loops = {e["from"] for e in body["edges"] if e["direction"] == "loop"}
    assert "investigator" in loops  # look again
    assert all(n["explain"] for n in body["nodes"])
    assert body["path"] == [] and body["runs"] == []


def test_a_path_runs_parent_to_child_and_waits_for_a_human_with_what_to_do() -> None:
    c, inc = _detected()
    SequentialRuntime(c.get("agent_core")).run(inc)
    body = _graph(c, inc)
    path = body["path"]
    assert [p["to"] for p in path] == [
        "triage", "investigator", "attribution", "impact", "planner", "waiting_human",
    ]  # fmt: skip
    assert path[0]["from"] == "start"
    assert all(p["from"] == q["to"] for q, p in zip(path, path[1:], strict=False))  # one chain
    assert [p["step"] for p in path] == list(range(1, len(path) + 1))
    investigator = next(p for p in path if p["to"] == "investigator")
    assert {"query_logs", "get_trace"} <= {d["tool"] for d in investigator["did"]}
    assert body["current"] == "waiting_human" and body["running"] is False
    assert body["human_ask"] == "Approve or reject the fix plan."


def test_a_second_run_continues_from_the_human_and_verification_failure_goes_backward() -> None:
    from chabagan.entrypoints.worker.loops.tail import extend_tails

    c, inc = _detected("D")
    client = TestClient(create_app(container=c))
    client.put("/agent/autonomy", json={"default": "L3", "reason": "runbook"}, headers=PLATFORM)
    runtime = SequentialRuntime(c.get("agent_core"))
    runtime.run(inc)
    run_id = c.get("incident_service").get(inc)["run_id"]
    for _ in range(40):  # the worker: apply, extend the tail, verify
        c.get("dispatcher").run_once(worker_id="test", topics=None)
        c.get("replay").tick(run_id)
        extend_tails(c)
        c.get("verifier").run_once()
        if c.get("incident_service").get(inc)["status"] not in ("EXECUTING", "VERIFYING"):
            break
    runtime.run(inc)

    body = _graph(c, inc)
    path = body["path"]
    assert len(body["runs"]) == 2 and {p["run_id"] for p in path} - {None} == {r["id"] for r in body["runs"]}
    assert all(p["from"] == q["to"] for q, p in zip(path, path[1:], strict=False))  # still one chain
    # between the runs the worker's verifier loop measured users, found no recovery and went back
    back = next(p for p in path if p["backward"])
    assert (back["from"], back["to"], back["by"]) == ("verifier", "planner", "worker")
    assert back["run_id"] is None and back["synthetic"] and "did not recover" in back["reason"]
    first_of_second = next(p for p in path if p["run_id"] == body["runs"][1]["id"])
    assert first_of_second["from"] == "waiting_human"  # the second run picks up the new plan's wait
    assert body["human_ask"] == "Approve or reject the fix plan."


def test_a_refused_ai_suggestion_stays_visible_next_to_the_move_code_used() -> None:
    c, inc = _detected()
    core = AgentCore(c.get("agent_core").d, ai_suggest=True, suggest=lambda sit, allowed, facts: "executor")
    core.run_sequential(inc)
    path = _graph(c, inc)["path"]
    refused = [p for p in path if not p["allowed"]]
    assert refused and all(p["suggested"] == "executor" and p["to"] != "executor" for p in refused)
    assert "not an allowed move" in refused[0]["reason"]


def test_a_killed_run_ends_at_stop() -> None:
    c, inc = _detected()
    autonomy = c.get("autonomy")
    calls = {"n": 0}

    def suggest(sit, allowed, facts):
        calls["n"] += 1
        if calls["n"] == 2:
            autonomy.set_kill_switch(on=True, actor="demo-sre", role="sre_oncall", reason="test")
        return allowed[0]

    AgentCore(c.get("agent_core").d, ai_suggest=True, suggest=suggest).run_sequential(inc)
    path = _graph(c, inc)["path"]
    assert path[-1]["to"] == "stop" and path[-1]["synthetic"] is True
    assert path[-1]["situation"] == "killed"


def test_unknown_incident_is_404_and_needs_no_role_to_view() -> None:
    c, _ = _detected()
    client = TestClient(create_app(container=c))
    assert client.get("/agent/graph?incident_id=INC-9999").status_code == 404
    assert client.get("/agent/graph", headers=SRE).status_code == 200


def test_a_human_approval_between_runs_is_an_amber_move_and_the_agent_finishes_from_there() -> None:
    """Pure domain: run 1 waits for approval, a person approves, users recover, run 2 learns and ends."""
    runs = [
        {"id": "AGR-1", "status": "waiting_human", "started_at": "1", "history_seq_start": 4,
         "history_seq_end": 6},
        {"id": "AGR-2", "status": "done", "started_at": "2", "history_seq_start": 8, "history_seq_end": 9},
    ]  # fmt: skip
    routes = {
        "AGR-1": [{"step_no": 1, "situation": "plan_held", "chosen": "waiting_human", "allowed": True}],
        "AGR-2": [
            {"step_no": 1, "situation": "recovered", "chosen": "learner", "allowed": True},
            {"step_no": 3, "situation": "learned", "chosen": "done", "allowed": True},
        ],
    }
    events = [
        {"seq": 3, "event_type": "cause_attributed", "actor": "attribution", "role": "system"},
        {"seq": 7, "event_type": "approval_granted", "actor": "demo-sre_oncall", "role": "sre_oncall"},
        {"seq": 8, "event_type": "recovery_verified", "actor": "verifier", "role": "system"},
    ]
    path = flow.build_path(runs, routes, {}, events)
    moves = [(p["from"], p["to"], p["by"]) for p in path]
    assert moves == [
        ("start", "attribution", "worker"),  # before the first run: the attribution loop
        ("attribution", "waiting_human", "agent"),
        ("waiting_human", "executor", "human"),  # a named person approved
        ("executor", "verifier", "worker"),  # the verifier loop saw users recover
        ("verifier", "learner", "agent"),
        ("learner", "done", "agent"),
    ]
    assert "demo-sre_oncall (sre_oncall) approved the plan" in path[2]["reason"]


def test_outputs_name_the_exact_settings_and_why_a_plan_waits() -> None:
    att = {
        "decision": "ATTRIBUTED", "object_kind": "DestinationRule", "object_name": "ledger-service",
        "changes": [{"field": "trafficPolicy.connectionPool.tcp.maxConnections", "previous": "200",
                     "current": "20"}],
    }  # fmt: skip
    assert flow.describe_attribution(att) == "cause: DestinationRule/ledger-service (maxConnections 200 → 20)"
    assert flow.short_field("http[0].retries.attempts") == "retries.attempts"
    declined = flow.describe_attribution({"decision": "DECLINED", "reason": "expected signal absent"})
    assert declined == "no cause named: expected signal absent"
    plan = flow.describe_plan("PLAN-1", "awaiting_approval", "set_field", "DestinationRule/ledger-service",
                              "hold", ["autonomy L1: a human must approve before execution"])  # fmt: skip
    assert plan.startswith("PLAN-1: set field on DestinationRule/ledger-service → hold (needs a named human)")
    assert "a human must approve" in plan


def test_every_step_of_a_full_run_carries_an_output() -> None:
    """Agent steps carry their tool results; worker steps carry what was produced (cause, plan)."""
    c, inc = _detected()
    SequentialRuntime(c.get("agent_core")).run(inc)
    path = _graph(c, inc)["path"]
    attribution = next(p for p in path if p["to"] == "attribution")
    assert any(d["result"].startswith("cause: ") and "→" in d["result"] for d in attribution["did"])
    planner = next(p for p in path if p["to"] == "planner")
    assert any("needs a named human" in d["result"] for d in planner["did"])
    for p in path:
        if p["by"] == "agent" and p["to"] not in ("waiting_human", "escalate", "done", "stop"):
            assert p["did"], f"step {p['step']} ({p['to']}) has no output"


def test_the_re_plan_step_names_the_new_plan_and_why_it_waits() -> None:
    from chabagan.entrypoints.worker.loops.tail import extend_tails

    c, inc = _detected("D")
    client = TestClient(create_app(container=c))
    client.put("/agent/autonomy", json={"default": "L3", "reason": "runbook"}, headers=PLATFORM)
    SequentialRuntime(c.get("agent_core")).run(inc)
    run_id = c.get("incident_service").get(inc)["run_id"]
    for _ in range(40):
        c.get("dispatcher").run_once(worker_id="test", topics=None)
        c.get("replay").tick(run_id)
        extend_tails(c)
        c.get("verifier").run_once()
        if c.get("incident_service").get(inc)["status"] not in ("EXECUTING", "VERIFYING"):
            break
    new_plan = c.get("plan_service").for_incident(inc)[-1]
    wait = [p for p in _graph(c, inc)["path"] if p["by"] == "worker" and p["to"] == "waiting_human"][-1]
    assert new_plan.id in wait["reason"] and "needs a named human" in wait["reason"]
    attribution = next(p for p in _graph(c, inc)["path"] if p["to"] == "attribution")
    assert any("→" in d["result"] for d in attribution["did"])  # the exact setting and its values
