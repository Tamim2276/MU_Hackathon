"""R15 + R9: the executor specialist reverts through a Git pull request when the plan says open_revert_pr."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from chabagan.application.agent.supervisor import AgentCore
from chabagan.application.agent.toolbox import ToolRefused
from chabagan.entrypoints.api.app import create_app
from tests.unit.agent.test_agent import SRE, _detected

PLATFORM = {"X-Actor": "demo-platform", "X-Role": "platform_engineer"}


def _git_core(c) -> AgentCore:
    """What `remediation.adapter: git_pr` in platform.yaml gives the agent."""
    base = c.get("agent_core")
    return AgentCore(replace(base.d, remediation_adapter="git_pr"), ai_suggest=False)


def _approve(c, inc: str) -> str:
    plan = c.get("plan_service").for_incident(inc)[-1]
    action = plan.primary
    if plan.status == "awaiting_approval":
        client = TestClient(create_app(container=c))
        r = client.post(
            f"/incidents/{inc}/approvals",
            json={
                "plan_id": plan.id,
                "action_id": action.id,
                "decision": "approved",
                "args_hash": action.args_hash,
            },
            headers=SRE,
        )
        assert r.status_code == 200, r.text
    return action.id


def test_g_the_agent_plans_a_revert_pr_then_executes_it_through_the_pr_tool() -> None:
    c, inc = _detected("G")
    core = _git_core(c)
    first = core.run_sequential(inc)
    plan = c.get("plan_service").for_incident(inc)[-1]
    assert plan.primary.type == "open_revert_pr"  # the agent's plan follows the configured adapter
    assert first["end_status"] == "AWAITING_APPROVAL"  # L1: a named human approves the PR first
    action_id = _approve(c, inc)

    run = core.run_sequential(inc)
    steps = [s for s in c.get("agent_store").steps(run["id"]) if s["tool"] == "open_revert_pr"]
    assert [s["arguments"]["dry_run"] for s in steps] == [True, False]  # dry run first, then the call
    assert "one PR per field" in steps[0]["result_summary"] and "->" in steps[0]["result_summary"]
    assert all(any(g["layer"] == "tool" for g in s["guardrails"]) for s in steps)
    executed = c.get("action_executor").executions(inc)
    assert [e.action_id for e in executed] == [action_id]

    run_id = c.get("incident_service").get(inc)["run_id"]
    c.get("dispatcher").run_once(worker_id="test", topics=None)
    prs = c.get("git_pr").pull_requests(run_id)
    assert prs and {p.action_id for p in prs} == {action_id}
    assert all(p.status == "merged" and p.sync_due_at is not None for p in prs)
    assert c.get("action_executor").executions(inc)[0].status == "awaiting_sync"


def test_the_pr_tool_needs_a_key_and_a_dry_run_and_only_reverts_git_actions() -> None:
    c, inc = _detected("G")
    core = _git_core(c)
    core.run_sequential(inc)
    action_id = _approve(c, inc)
    ctx = core.begin(inc, runtime="sequential")
    with pytest.raises(ToolRefused):
        core.tools.call(ctx, "executor", "open_revert_pr", {"action_id": action_id})  # no key
    with pytest.raises(ToolRefused):
        core.tools.call(ctx, "executor", "open_revert_pr",
                        {"action_id": action_id, "idempotency_key": "k", "dry_run": False})  # fmt: skip
    preview = core.tools.call(ctx, "executor", "open_revert_pr",
                              {"action_id": action_id, "idempotency_key": "k", "dry_run": True})  # fmt: skip
    assert preview["dry_run"] and preview["preview"] and c.get("action_executor").executions(inc) == []
    assert all(p["git_now"] != p["pr_sets"] for p in preview["preview"])


def test_a_simulated_cluster_action_is_not_sent_to_git() -> None:
    c, inc = _detected("D")
    core = c.get("agent_core")  # default config: simulated_cluster
    core.run_sequential(inc)
    plan = c.get("plan_service").for_incident(inc)[-1]
    assert plan.primary.type != "open_revert_pr"
    ctx = core.begin(inc, runtime="sequential")
    args = {"action_id": plan.primary.id, "idempotency_key": "k", "dry_run": True}
    out = core.tools.call(ctx, "executor", "open_revert_pr", args)
    assert "not a Git revert" in out["summary"]


def test_without_a_pr_adapter_nothing_changes() -> None:
    c, inc = _detected("G")
    base = _git_core(c)
    core = AgentCore(replace(base.d, pull_requests=None), ai_suggest=False)
    core.run_sequential(inc)
    action_id = _approve(c, inc)
    ctx = core.begin(inc, runtime="sequential")
    out = core.tools.call(ctx, "executor", "open_revert_pr",
                          {"action_id": action_id, "idempotency_key": "k", "dry_run": True})  # fmt: skip
    assert out["available"] is False and c.get("action_executor").executions(inc) == []


def test_after_a_human_approves_at_l1_the_agent_executes_the_primary_action_once() -> None:
    """The approval marks the plan approved (not the action): the executor still finds the primary action,
    runs it once, and a second run does not dispatch it again."""
    c, inc = _detected("D")
    core = c.get("agent_core")
    core.run_sequential(inc)
    action_id = _approve(c, inc)
    run = core.run_sequential(inc)
    tools = [s["tool"] for s in c.get("agent_store").steps(run["id"]) if s["tool"]]
    assert tools.count("apply_simulated_action") == 2  # dry run, then the call
    assert [e.action_id for e in c.get("action_executor").executions(inc)] == [action_id]
    core.run_sequential(inc)
    assert [e.action_id for e in c.get("action_executor").executions(inc)] == [action_id]
