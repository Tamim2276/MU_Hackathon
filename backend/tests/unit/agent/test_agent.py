"""R15 agent: supervisor + specialists, trajectories, autonomy, kill switch, take over (ET-68..ET-70m)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from chabagan.adapters.agent_langgraph.graph import LangGraphRuntime
from chabagan.adapters.agent_sequential.runtime import SequentialRuntime
from chabagan.application.agent.supervisor import AgentCore
from chabagan.application.agent.toolbox import RunContext, ToolRefused
from chabagan.entrypoints.api.app import create_app
from tests.unit.slo.test_indicators_and_detector import _container, _replay_to_end

SRE = {"X-Actor": "demo-sre", "X-Role": "sre_oncall"}


def _detected(scenario: str = "A", c=None):
    """An incident just opened by the detector: nothing attributed yet, the agent does the rest."""
    c = c or _container()
    run_id = _replay_to_end(c, scenario, "corrected")
    inc = next(r.incident_id for r in c.get("detections").list(run_id) if r.incident_id)
    return c, inc


def _moves(c, run_id: str) -> list[tuple[str, str]]:
    return [(d["situation"], d["chosen"]) for d in c.get("agent_store").routes(run_id)]


def test_a_from_detection_to_a_held_plan_waiting_for_a_named_human() -> None:
    c, inc = _detected()
    run = SequentialRuntime(c.get("agent_core")).run(inc)
    assert run["status"] == "waiting_human" and run["end_status"] == "AWAITING_APPROVAL"
    assert [m for _, m in _moves(c, run["id"])] == [
        "triage", "investigator", "attribution", "impact", "planner", "waiting_human",
    ]  # fmt: skip


def test_et70e_langgraph_and_sequential_reach_the_same_state() -> None:
    c1, inc1 = _detected()
    c2, inc2 = _detected()
    seq = SequentialRuntime(c1.get("agent_core")).run(inc1)
    graph = LangGraphRuntime(c2.get("agent_core")).run(inc2)
    assert graph["runtime"] == "langgraph" and seq["runtime"] == "sequential"
    assert (graph["status"], graph["end_status"]) == (seq["status"], seq["end_status"])
    assert _moves(c1, seq["id"]) == _moves(c2, graph["id"])


def test_et70d_trajectory_replays_steps_in_order_with_tools_guardrails_and_costs() -> None:
    c, inc = _detected()
    run = SequentialRuntime(c.get("agent_core")).run(inc)
    body = TestClient(create_app(container=c)).get(f"/agent/runs/{run['id']}/trajectory").json()
    steps = body["steps"]
    assert [s["step_no"] for s in steps] == sorted(s["step_no"] for s in steps)
    tool_steps = [s for s in steps if s["tool"]]
    assert {"evaluate_slo", "query_logs", "get_trace", "propose_attribution", "propose_plan"} <= {
        s["tool"] for s in tool_steps
    }
    for s in tool_steps:
        assert {"arguments", "guardrails", "duration_ms", "tokens_in", "tokens_out", "model"} <= s.keys()
        assert any(g["layer"] == "tool" for g in s["guardrails"])
    assert all(d["allowed"] for d in body["route_decisions"])


def test_et70i_an_illegal_suggestion_is_refused_recorded_and_the_default_move_used() -> None:
    c, inc = _detected()
    core = AgentCore(c.get("agent_core").d, ai_suggest=True, suggest=lambda sit, allowed, facts: "executor")
    run = core.run_sequential(inc)
    routes = c.get("agent_store").routes(run["id"])
    refused = [r for r in routes if not r["allowed"]]
    assert refused and all(
        r["suggested"] == "executor" and "not an allowed move" in r["reason"] for r in refused
    )
    assert run["end_status"] == "AWAITING_APPROVAL"  # the AI could not skip a step or the approval


def test_et70l_ai_suggest_on_and_off_reach_the_same_state() -> None:
    c1, inc1 = _detected()
    c2, inc2 = _detected()
    off = AgentCore(c1.get("agent_core").d, ai_suggest=False).run_sequential(inc1)
    on = AgentCore(c2.get("agent_core").d, ai_suggest=True,
                   suggest=lambda sit, allowed, facts: allowed[0]).run_sequential(inc2)  # fmt: skip
    assert (on["status"], on["end_status"]) == (off["status"], off["end_status"])


def test_et70j_a_specialist_cannot_call_a_tool_outside_its_allowlist() -> None:
    c, inc = _detected()
    core = c.get("agent_core")
    ctx = core.begin(inc, runtime="sequential")
    with pytest.raises(ToolRefused) as err:
        core.tools.call(ctx, "triage", "query_logs")
    assert err.value.decision.guard == "agent_allowlist"
    with pytest.raises(ToolRefused):
        core.tools.call(ctx, "executor", "apply_simulated_action", {"action_id": "ACT-1"})  # no key


def test_et70k_one_shared_budget_counts_supervisor_and_specialist_steps() -> None:
    c, inc = _detected()
    run = SequentialRuntime(c.get("agent_core")).run(inc, max_steps=4)
    assert run["status"] == "stopped_budget" and "step 5 > max 4" in run["stop_reason"]
    assert len(c.get("agent_store").routes(run["id"])) == 2  # 2 supervisor turns + 2 specialists = 4


def test_et69_kill_switch_stops_a_running_agent_within_one_step() -> None:
    c, inc = _detected()
    autonomy = c.get("autonomy")
    calls = {"n": 0}

    def suggest(sit, allowed, facts):
        calls["n"] += 1
        if calls["n"] == 2:
            autonomy.set_kill_switch(on=True, actor="demo-sre", role="sre_oncall", reason="test")
        return allowed[0]

    run = AgentCore(c.get("agent_core").d, ai_suggest=True, suggest=suggest).run_sequential(inc)
    assert run["status"] == "killed"
    assert len(c.get("agent_store").routes(run["id"])) == 2  # stopped at the next supervisor turn
    assert autonomy.level("set_field", None).value == "L0"
    client = TestClient(create_app(container=c))
    assert client.get("/system/status").json()["kill_switch"] is True


def test_et70a_take_over_stops_the_agent_and_refuses_further_runs() -> None:
    c, inc = _detected()
    client = TestClient(create_app(container=c))
    run = client.post(f"/incidents/{inc}/agent/run", headers=SRE).json()
    over = client.post(f"/agent/runs/{run['id']}/takeover", json={"reason": "I own this"}, headers=SRE).json()
    assert over["owner"] == "demo-sre" and over["run"]["status"] == "taken_over"
    again = client.post(f"/incidents/{inc}/agent/run", headers=SRE)
    assert again.status_code == 409
    client.post(f"/incidents/{inc}/agent/release", headers=SRE)
    assert client.post(f"/incidents/{inc}/agent/run", headers=SRE).status_code == 200


def test_et68_the_same_action_held_at_l1_runs_at_l3_after_the_operator_raises_autonomy() -> None:
    c, first = _detected("D")
    client = TestClient(create_app(container=c))
    held = client.post(f"/incidents/{first}/agent/run", headers=SRE).json()
    assert held["end_status"] == "AWAITING_APPROVAL"
    plan = c.get("plan_service").for_incident(first)[-1]
    assert any(v.guard == "autonomy" and v.outcome == "hold" for v in plan.primary.verdicts)

    raised = client.put("/agent/autonomy", json={"default": "L3", "reason": "trusted runbook"},
                        headers={"X-Actor": "demo-platform", "X-Role": "platform_engineer"})  # fmt: skip
    assert raised.status_code == 200 and raised.json()["default"] == "L3"
    history = client.get("/history/SETTINGS-agent").json()
    assert history[-1]["event_type"] == "autonomy_changed"

    _, second = _detected("D", c)
    run = client.post(f"/incidents/{second}/agent/run", headers=SRE).json()
    plan2 = c.get("plan_service").for_incident(second)[-1]
    autonomy = next(v for v in plan2.primary.verdicts if v.guard == "autonomy")
    assert autonomy.outcome == "pass" and plan2.primary.decision == "allow"
    # ran without approval at L3, then the agent hands over to the worker and the verifier loop
    assert (run["status"], run["end_status"]) == ("waiting_human", "EXECUTING")
    executed = c.get("action_executor").executions(second)
    assert [e.action_id for e in executed] == [plan2.primary.id]
    assert plan2.primary.type == plan.primary.type  # the same action that was held for the first incident


def test_et70c_one_specific_question_then_the_answer_resumes_review() -> None:
    c, inc = _detected()
    core = c.get("agent_core")
    ctx: RunContext = core.begin(inc, runtime="sequential")
    first = core.tools.call(ctx, "attribution", "ask_operator", {"question": "Was the cap deliberate?"})
    second = core.tools.call(ctx, "attribution", "ask_operator", {"question": "Another one?"})
    assert second["question_id"] == first["question_id"]  # exactly one open question
    client = TestClient(create_app(container=c))
    qs = client.get(f"/incidents/{inc}/questions").json()
    assert len(qs) == 1 and qs[0]["answer"] is None
    out = client.post(f"/incidents/{inc}/questions/{qs[0]['id']}/answer",
                      json={"answer": "yes, during the freeze"}, headers=SRE).json()  # fmt: skip
    assert out["question"]["answer"] == "yes, during the freeze"


def test_runner_loop_is_off_by_default_and_picks_due_incidents() -> None:
    from chabagan.entrypoints.worker.loops import agent_runner

    c, inc = _detected()
    assert agent_runner.run_due(c) == 0  # runner.auto: false in agent.yaml
    assert inc in agent_runner.due(c)
    assert agent_runner.LOOP.name == "agent_runner"


def test_et70m_action_succeeded_but_users_did_not_recover_replans_and_waits_for_a_human() -> None:
    """The verifier is the critic: a dispatched action is not success until the SLI recovers."""
    from chabagan.entrypoints.worker.loops.tail import extend_tails

    c, inc = _detected("D")
    client = TestClient(create_app(container=c))
    platform = {"X-Actor": "demo-platform", "X-Role": "platform_engineer"}
    client.put("/agent/autonomy", json={"default": "L3", "reason": "runbook"}, headers=platform)
    runtime = SequentialRuntime(c.get("agent_core"))
    first = runtime.run(inc)
    assert (first["status"], first["end_status"]) == ("waiting_human", "EXECUTING")

    run_id = c.get("incident_service").get(inc)["run_id"]
    for _ in range(40):  # what the worker does: apply, extend the tail, verify
        c.get("dispatcher").run_once(worker_id="test", topics=None)
        c.get("replay").tick(run_id)
        extend_tails(c)
        c.get("verifier").run_once()
        if c.get("incident_service").get(inc)["status"] not in ("EXECUTING", "VERIFYING"):
            break
    kinds = [e["event_type"] for e in client.get(f"/history/{inc}").json()]
    assert "action_executed" in kinds and "verification_failed" in kinds
    plans = c.get("plan_service").for_incident(inc)
    tried = plans[0].primary.args_hash
    assert all(a.args_hash != tried for a in plans[-1].actions)  # the same step is never proposed twice

    second = runtime.run(inc)
    assert second["status"] == "waiting_human"
    assert second["end_status"] in ("AWAITING_APPROVAL", "ESCALATED")
