"""Budget layer: per incident run, steps, tool calls, tokens and wall clock; per hour, executed actions; and
the same plan more than `max_identical_plans` times is a loop (plan 4.16, ET-70g, scenario R F5)."""

from __future__ import annotations

import hashlib
import json
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from chabagan.domain.guardrails.model import ALLOW, REJECT, GuardrailDecision

HOUR = 3600.0
# fields that do not change what a plan does (a model may vary them between identical plans)
VOLATILE = frozenset({"note", "rationale", "reasoning", "confidence", "idempotency_key", "incident_id"})


@dataclass(frozen=True)
class Budget:
    max_agent_steps: int = 12
    max_tool_calls: int = 30
    max_tokens: int = 60000
    max_wall_clock_seconds: float = 300
    max_identical_plans: int = 2
    max_actions_per_hour: int = 3

    @classmethod
    def from_config(cls, cfg: Mapping[str, Any] | None) -> Budget:
        cfg = cfg or {}
        base = cls()
        return cls(
            **{k: type(getattr(base, k))(cfg.get(k, getattr(base, k))) for k in base.__dataclass_fields__}
        )


def plan_fingerprint(proposal: Mapping[str, Any]) -> str:
    stable = {k: v for k, v in proposal.items() if k not in VOLATILE}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _reject(guard: str, reason: str) -> GuardrailDecision:
    return GuardrailDecision("budget", guard, REJECT, reason)


@dataclass
class BudgetTracker:
    """One shared budget for an agent run. Every check returns a decision; reject = stop and escalate."""

    budget: Budget
    clock: Callable[[], float]
    started_at: float | None = None
    steps: int = 0
    tool_calls: int = 0
    tokens: int = 0
    plans: dict[str, int] = field(default_factory=dict)
    actions: deque[float] = field(default_factory=deque)

    def __post_init__(self) -> None:
        if self.started_at is None:
            self.started_at = self.clock()

    def _wall(self) -> GuardrailDecision | None:
        elapsed = self.clock() - float(self.started_at or 0)
        if elapsed > self.budget.max_wall_clock_seconds:
            return _reject("wall_clock", f"{elapsed:.0f} s > {self.budget.max_wall_clock_seconds:.0f} s")
        return None

    def step(self) -> GuardrailDecision:
        self.steps += 1
        if self.steps > self.budget.max_agent_steps:
            return _reject("steps", f"step {self.steps} > max {self.budget.max_agent_steps}")
        return self._wall() or GuardrailDecision("budget", "steps", ALLOW, f"step {self.steps}")

    def tool_call(self) -> GuardrailDecision:
        self.tool_calls += 1
        if self.tool_calls > self.budget.max_tool_calls:
            return _reject("tool_calls", f"tool call {self.tool_calls} > max {self.budget.max_tool_calls}")
        return self._wall() or GuardrailDecision(
            "budget", "tool_calls", ALLOW, f"tool call {self.tool_calls}"
        )

    def spend_tokens(self, tokens_in: int, tokens_out: int = 0) -> GuardrailDecision:
        self.tokens += max(0, tokens_in) + max(0, tokens_out)
        if self.tokens > self.budget.max_tokens:
            return _reject("tokens", f"{self.tokens} tokens > max {self.budget.max_tokens}")
        return GuardrailDecision("budget", "tokens", ALLOW, f"{self.tokens} tokens")

    def plan(self, proposal: Mapping[str, Any]) -> GuardrailDecision:
        key = plan_fingerprint(proposal)
        self.plans[key] = self.plans.get(key, 0) + 1
        seen = self.plans[key]
        if seen > self.budget.max_identical_plans:
            return _reject(
                "identical_plans",
                f"the same plan was proposed {seen} times (max {self.budget.max_identical_plans}): a loop",
            )
        return self._wall() or GuardrailDecision("budget", "identical_plans", ALLOW, f"plan seen {seen}x")

    def action(self) -> GuardrailDecision:
        now = self.clock()
        while self.actions and now - self.actions[0] >= HOUR:
            self.actions.popleft()
        if len(self.actions) >= self.budget.max_actions_per_hour:
            return _reject(
                "actions_per_hour",
                f"{len(self.actions)} actions in the last hour (max {self.budget.max_actions_per_hour})",
            )
        self.actions.append(now)
        return GuardrailDecision("budget", "actions_per_hour", ALLOW, f"{len(self.actions)} this hour")
