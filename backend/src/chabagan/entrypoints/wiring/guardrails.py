"""Guardrail wiring [Ragib] (R16): the log store and GuardrailService. Auto-discovered by wiring/__init__."""

from __future__ import annotations

from typing import Any

from chabagan.adapters.persistence.memory.guardrails import InMemoryGuardrailLog
from chabagan.application.agent.guardrails import GuardrailService
from chabagan.domain.guardrails import Budget, InputGuard, ToolGuard
from chabagan.domain.shared.errors import DomainError
from chabagan.entrypoints.wiring.decision import MEMORY_URL_PREFIX


def _log(settings: Any) -> Any:
    if settings.database_url.startswith(MEMORY_URL_PREFIX):
        return InMemoryGuardrailLog()
    from chabagan.adapters.persistence.sqlalchemy.base import create_all, make_engine, make_session_factory
    from chabagan.adapters.persistence.sqlalchemy.repo_guardrails import SqlGuardrailLog

    engine = make_engine(settings.database_url)
    create_all(engine)
    return SqlGuardrailLog(make_session_factory(engine))


def _allowed(c: Any) -> set[str]:
    """The allowlist: the safety catalogue's action types plus the agent's tools (agent.yaml)."""
    tools = c.get("agent_config").get("tools", {}) or {}
    names = set(c.get("safety_config").actions)
    for group in ("read", "propose", "write"):
        names.update(tools.get(group, []) or [])
    return names


def _service(c: Any) -> GuardrailService:
    cfg = c.get("agent_config")
    autonomy = c.get("autonomy")
    reader = c.get("evidence_reader")

    def exists(run_id: str, ref: str) -> bool:
        try:
            reader.item(run_id, ref)
        except DomainError:
            return False
        return True

    def level(action: str, override: str | None) -> str:
        found = autonomy.level(action, override)
        return str(getattr(found, "value", found))

    return GuardrailService(
        c.get("guardrail_log"),
        c.get("incident_service"),
        c.get("run_repository"),
        c.get("telemetry_store"),
        InputGuard(cfg.get("injection_patterns", []) or []),
        ToolGuard(_allowed(c), (cfg.get("tools", {}) or {}).get("write", []) or []),
        Budget.from_config(cfg.get("budgets")),
        level,
        exists,
    )


def register(container: Any, settings: Any) -> None:
    container.provide("guardrail_log", lambda c: _log(settings))
    container.provide("guardrail_service", _service)
