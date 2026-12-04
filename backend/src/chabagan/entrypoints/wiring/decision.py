"""Ragib's registrations in the composition root (decision side: persistence, incidents)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from chabagan.adapters.persistence.memory.uow import InMemoryUnitOfWork
from chabagan.adapters.persistence.memory.world import InMemoryWorldState
from chabagan.adapters.reasoning.rules import RulesReasoning
from chabagan.adapters.remediation.git_pr import GitPullRequest, RoutedRemediation
from chabagan.adapters.remediation.simulated_cluster import SimulatedCluster
from chabagan.application.agent.guarded_reasoning import GuardedReasoning
from chabagan.application.ports.uow import UnitOfWork
from chabagan.application.usecases.decision.actions import ActionExecutor
from chabagan.application.usecases.decision.controller_sim import ControllerSimulator
from chabagan.application.usecases.decision.dispatch import Dispatcher
from chabagan.application.usecases.decision.gitops_sync import GitOpsSync
from chabagan.application.usecases.decision.incidents import IncidentService
from chabagan.application.usecases.decision.plans import AutonomyPolicy, GuardFacts, NoFacts, PlanService
from chabagan.application.usecases.decision.status import DecisionStatus
from chabagan.application.usecases.decision.target_facts import PlatformFacts
from chabagan.application.usecases.decision.verify import Verifier
from chabagan.domain.remediation.verification import VerificationConfig
from chabagan.domain.safety import SafetyConfig

MEMORY_URL_PREFIX = "memory"


class WallClock:
    """Used until Yeaser's replay clock is registered; same shape as the Clock port."""

    def now(self, run_id: str | None = None) -> datetime:
        return datetime.now(UTC)


def _guard_facts(c: Any) -> GuardFacts:
    """Real target facts once Yeaser's platform context and change events are registered."""
    try:
        return PlatformFacts(c.get("platform_context"), c.get("change_query"), c.get("decision_clock"))
    except KeyError:
        return NoFacts()


def _uow_factory(settings: Any) -> Callable[[], UnitOfWork]:
    if settings.database_url.startswith(MEMORY_URL_PREFIX):
        return InMemoryUnitOfWork.factory()
    from chabagan.adapters.persistence.sqlalchemy.base import create_all, make_engine, make_session_factory
    from chabagan.adapters.persistence.sqlalchemy.repo_reference import seed_reference_data
    from chabagan.adapters.persistence.sqlalchemy.uow import SqlUnitOfWork

    engine = make_engine(settings.database_url)
    create_all(engine)  # idempotent (plan 5.9)
    with make_session_factory(engine)() as session:
        seed_reference_data(session)
        session.commit()
    return SqlUnitOfWork.factory(engine)


def _fail_closed(factory: Callable[[], UnitOfWork], settings: Any) -> Callable[[], UnitOfWork]:
    """FAULT_AUDIT_STORE_DOWN=1 (test/demo only): the audit trail refuses writes, so nothing executes."""
    if getattr(settings, "fault_audit_store_down", False):
        from chabagan.adapters.persistence.fault import audit_store_down

        return audit_store_down(factory)
    return factory


def _reasoning_chain(cfg: dict[str, Any], settings: Any) -> list[Any]:
    """agent.yaml `reasoning:` -> adapters in order; the rules adapter is always last (plan 4.21).

    adapter: rules -> rules only · fault -> llm-faults.json replay, then rules · llm -> the `llm.chain`
    entries that can run here (Gemini Live needs GEMINI_API_KEY in .env), then rules.
    """
    from pathlib import Path

    mode = str(cfg.get("adapter", "rules"))
    chain: list[Any] = []
    if mode == "fault":
        from chabagan.adapters.reasoning.fault import FaultReasoning

        path = Path(str(cfg.get("fault_file", "fixtures/agentic/llm-faults.json")))
        if not path.is_absolute():
            path = settings.fixtures_path.parent / path
        chain.append(FaultReasoning.from_file(path))
    elif mode == "llm":
        llm = cfg.get("llm", {}) or {}
        for name in llm.get("chain", []) or []:
            if name == "gemini_live" and settings.gemini_configured:
                from chabagan.adapters.reasoning.gemini_live import GeminiLiveClient, GeminiReasoning

                g = llm.get("gemini_live", {}) or {}
                client = GeminiLiveClient(
                    api_key=settings.gemini_api_key.get_secret_value(),
                    model=str(g.get("model", "gemini-3.8-live")),
                    api_version=str(g.get("api_version", "v1beta")),
                    timeout_seconds=float(g.get("timeout_seconds", 25)),
                )
                chain.append(GeminiReasoning(client.ask, client.model))
            # ollama_qwen: not built (team decision for CP2); the chain goes straight to rules
    chain.append(RulesReasoning())
    return chain


def _yaml(settings: Any, name: str) -> dict[str, Any]:
    import yaml

    return yaml.safe_load((settings.config_path / name).read_text()) or {}


class ScenarioOrWallClock:
    """Scenario time for a run the scenario clock knows; wall time otherwise (never a 500)."""

    def __init__(self, scenario: Any) -> None:
        self._scenario = scenario
        self._wall = WallClock()

    def now(self, run_id: str | None = None) -> datetime:
        try:
            return self._scenario.now(run_id)
        except KeyError:  # an incident whose run is unknown to this clock (e.g. seeded by hand)
            return self._wall.now(run_id)


def _clock(c: Any) -> Any:
    """Yeaser's scenario clock when it is registered (replays get scenario time), else the wall clock."""
    try:
        return ScenarioOrWallClock(c.get("clock"))
    except KeyError:
        return WallClock()


def _world(settings: Any) -> Any:
    if settings.database_url.startswith(MEMORY_URL_PREFIX):
        return InMemoryWorldState()
    from chabagan.adapters.persistence.sqlalchemy.base import create_all, make_engine, make_session_factory
    from chabagan.adapters.persistence.sqlalchemy.repo_world import SqlWorldState

    engine = make_engine(settings.database_url)
    create_all(engine)
    return SqlWorldState(make_session_factory(engine))


def _autonomy(c: Any) -> Any:
    """Live autonomy (wiring/agent.py: operator changes and the kill switch apply at the next decision);
    the static agent.yaml policy when only the decision wiring is loaded (e.g. in tests)."""
    if c.has("autonomy"):
        return c.get("autonomy")
    return AutonomyPolicy.from_mapping(c.get("agent_config").get("autonomy", {}) or {})


def _desired_state(c: Any) -> Any:
    """What Git says for a run: the latest committed value of every field (out-of-band edits excluded)."""
    from chabagan.application.usecases.decision.target_facts import EARLIEST, LATEST

    def rows(run_id: str) -> list[tuple[str | None, str | None, str, str, str]]:
        try:
            events = c.get("change_query").changes(run_id, EARLIEST, LATEST).items
        except KeyError:
            return []
        latest: dict[tuple[str, str], Any] = {}
        for e in sorted(events, key=lambda e: (e.at, e.ref)):
            if e.source == "git" and e.target and e.field and e.current is not None:
                latest[(e.target, e.field)] = e
        return [(e.repo, e.path, t, f, str(e.current)) for (t, f), e in latest.items()]

    return rows


def _controllers(c: Any) -> Any:
    def of(run_id: str) -> list[Any]:
        try:
            return list(c.get("platform_context").controllers(run_id))
        except KeyError:
            return []

    return of


def _git_pr(c: Any, settings: Any) -> GitPullRequest:
    import tempfile
    from pathlib import Path

    if settings.database_url.startswith(MEMORY_URL_PREFIX):  # in-memory runs: repos die with the process
        root = Path(tempfile.mkdtemp(prefix="chabagan-gitops-"))
    else:
        root = settings.gitops_path
    remediation = c.get("platform_config").get("remediation") or {}
    return GitPullRequest(
        root,
        c.get("world_state"),
        _desired_state(c),
        _controllers(c),
        c.get("decision_clock"),
        value_rules=c.get("safety_config").value_rules,
        sync_delay_seconds=int(remediation.get("sync_delay_seconds", 30)),
    )


def register(container: Any, settings: Any) -> None:
    container.provide("decision_clock", _clock)
    container.provide("uow_factory", lambda c: _fail_closed(_uow_factory(settings), settings))
    container.provide("decision_status", lambda c: DecisionStatus(c.get("uow_factory")))
    container.provide(
        "incident_service", lambda c: IncidentService(c.get("uow_factory"), c.get("decision_clock"))
    )
    container.provide("safety_config", lambda c: SafetyConfig.from_mapping(_yaml(settings, "safety.yaml")))
    container.provide("agent_config", lambda c: _yaml(settings, "agent.yaml"))
    container.provide(
        "plan_service",
        lambda c: PlanService(
            c.get("uow_factory"),
            c.get("decision_clock"),
            c.get("safety_config"),
            _autonomy(c),
            approval_timeout_minutes=int(
                c.get("agent_config").get("approvals", {}).get("timeout_minutes", 10)
            ),
            facts=c.get("guard_facts"),
        ),
    )
    container.provide(
        "guarded_reasoning",
        lambda c: GuardedReasoning(
            _reasoning_chain(c.get("agent_config").get("reasoning", {}) or {}, settings),
            c.get("agent_config").get("injection_patterns", []),
            breaker=(c.get("agent_config").get("reasoning", {}) or {}).get("breaker"),
        ),
    )
    container.provide(
        "action_executor", lambda c: ActionExecutor(c.get("uow_factory"), c.get("decision_clock"))
    )
    # names Yeaser's wiring reads when present (his replay seeds the world; his detector opens incidents)
    container.provide("world_state", lambda c: _world(settings))
    # Yeaser's detector, attribution and impact loops write incidents through this name
    container.provide_default("incident_command", lambda c: c.get("incident_service"))
    container.provide("platform_config", lambda c: _yaml(settings, "platform.yaml"))
    container.provide(
        "remediation_default",
        lambda c: str(
            (c.get("platform_config").get("remediation") or {}).get("adapter", "simulated_cluster")
        ),
    )
    container.provide("git_pr", lambda c: _git_pr(c, settings))
    # both paths always exist; `remediation.adapter` (platform.yaml) only picks the default plan action
    container.provide(
        "remediation", lambda c: RoutedRemediation(SimulatedCluster(c.get("world_state")), c.get("git_pr"))
    )
    container.provide(
        "gitops_sync",
        lambda c: GitOpsSync(c.get("uow_factory"), c.get("remediation"), c.get("decision_clock")),
    )
    container.provide(
        "dispatcher",
        lambda c: Dispatcher(c.get("uow_factory"), c.get("remediation"), c.get("decision_clock")),
    )
    container.provide("guard_facts", _guard_facts)
    container.provide(
        "verifier",
        lambda c: Verifier(
            c.get("uow_factory"),
            c.get("indicator_evaluator"),  # Yeaser's, on the tail telemetry
            c.get("world_state"),
            c.get("remediation"),
            c.get("plan_service"),
            VerificationConfig.from_mapping(
                c.get("safety_config").verification, c.get("safety_config").max_remediation_attempts
            ),
            c.get("decision_clock"),
        ),
    )
    container.provide(
        "controller_sim",
        lambda c: ControllerSimulator(
            c.get("uow_factory"), c.get("world_state"), c.get("guard_facts"), c.get("decision_clock")
        ),
    )
