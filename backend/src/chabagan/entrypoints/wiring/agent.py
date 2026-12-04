"""Agent wiring [Ragib] (R15): live autonomy + kill switch, trajectory store, the agent core and runtimes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from chabagan.adapters.persistence.memory.agent import InMemoryAgentStore, InMemorySettings
from chabagan.application.agent.autonomy import LiveAutonomy
from chabagan.application.agent.supervisor import AgentCore
from chabagan.application.agent.toolbox import AgentDeps
from chabagan.entrypoints.wiring.decision import MEMORY_URL_PREFIX


def _sessions(settings: Any) -> Any:
    from chabagan.adapters.persistence.sqlalchemy.base import create_all, make_engine, make_session_factory

    engine = make_engine(settings.database_url)
    create_all(engine)
    return make_session_factory(engine)


def _store(settings: Any) -> Any:
    if settings.database_url.startswith(MEMORY_URL_PREFIX):
        return InMemoryAgentStore()
    from chabagan.adapters.persistence.sqlalchemy.repo_agent import SqlAgentStore

    return SqlAgentStore(_sessions(settings))


def _settings_store(settings: Any) -> Any:
    if settings.database_url.startswith(MEMORY_URL_PREFIX):
        return InMemorySettings()
    from chabagan.adapters.persistence.sqlalchemy.repo_agent import SqlSettings

    return SqlSettings(_sessions(settings))


def _now() -> datetime:
    return datetime.now(UTC)


def _deps(c: Any) -> AgentDeps:
    reasoning = c.get("guarded_reasoning").status()
    first = (reasoning.get("adapters") or [{}])[0]
    guard = c.get("guardrail_service")
    return AgentDeps(
        incidents=c.get("incident_service"),
        plans=c.get("plan_service"),
        executor=c.get("action_executor"),
        telemetry=c.get("telemetry_store"),
        runs=c.get("run_repository"),
        indicators=c.get("indicators"),
        attributions=c.get("attributions"),
        impacts=c.get("impacts"),
        attribute_cause=c.get("attribute_cause"),
        assess_impact=c.get("assess_impact"),
        guardrails=guard,
        autonomy=c.get("autonomy"),
        store=c.get("agent_store"),
        input_guard=guard.input_guard,
        tool_guard=guard.tool_guard,
        now=_now,
        reasoning_name=str(first.get("name") or "rules"),
        reasoning_model=first.get("model"),
        pull_requests=c.get("git_pr") if c.has("git_pr") else None,
        remediation_adapter=str(c.get("remediation_default"))
        if c.has("remediation_default")
        else "simulated_cluster",
    )


def _core(c: Any) -> AgentCore:
    cfg = c.get("agent_config")
    ai_suggest = bool((cfg.get("supervisor") or {}).get("ai_suggest", False))
    # No model decides the next agent yet: with ai_suggest on, the rules suggester proposes the default
    # move and the supervisor still checks it against ALLOWED_MOVES (the same path an LLM suggestion takes).
    return AgentCore(_deps(c), ai_suggest=ai_suggest, suggest=lambda sit, allowed, facts: allowed[0])


def _runtime(c: Any) -> Any:
    name = str(c.get("agent_config").get("runtime", "sequential"))
    if name == "langgraph":
        from chabagan.adapters.agent_langgraph.graph import LangGraphRuntime

        return LangGraphRuntime(c.get("agent_core"))
    from chabagan.adapters.agent_sequential.runtime import SequentialRuntime

    return SequentialRuntime(c.get("agent_core"))


def register(container: Any, settings: Any) -> None:
    container.provide("agent_store", lambda c: _store(settings))
    container.provide("agent_settings", lambda c: _settings_store(settings))
    container.provide(
        "autonomy",
        lambda c: LiveAutonomy(
            c.get("agent_config").get("autonomy", {}) or {},
            c.get("agent_settings"),
            c.get("uow_factory"),
            _now,
        ),
    )
    container.provide("agent_core", _core)
    container.provide("agent_runtime", _runtime)
