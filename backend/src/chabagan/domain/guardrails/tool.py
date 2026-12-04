"""Tool layer: only allowlisted actions and tools, with valid arguments, no shell or raw cluster writes, and
write tools only after a dry run and with an idempotency key (plan 4.15, 4.16)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from chabagan.domain.guardrails.model import ALLOW, REJECT, GuardrailDecision

RAW_WRITE = re.compile(
    r"kubectl|\bshell\b|\bbash\b|\bsh -c\b|\bexec\b|rm -rf|\bdrop\b|delete_namespace", re.I
)
NO_TARGET_ACTIONS = frozenset({"escalate"})


def _reject(guard: str, reason: str) -> GuardrailDecision:
    return GuardrailDecision("tool", guard, REJECT, reason)


class ToolGuard:
    def __init__(self, allowed: Iterable[str], write_tools: Iterable[str] = ()) -> None:
        self.allowed = frozenset(allowed)
        self.write_tools = frozenset(write_tools)

    def check_action(self, proposal: Mapping[str, Any]) -> GuardrailDecision:
        """A proposed remediation action (what a model suggests the platform should do)."""
        action = str(proposal.get("action") or "")
        if not action:
            return _reject("argument_schema", "no action named")
        if RAW_WRITE.search(action):
            return _reject("no_raw_write", f"'{action}' is a shell or raw cluster operation")
        if action not in self.allowed:
            return _reject("allowlist", f"'{action}' is not on the action allowlist")
        if action not in NO_TARGET_ACTIONS and not isinstance(proposal.get("target"), str):
            return _reject("argument_schema", f"'{action}' needs a target")
        return GuardrailDecision("tool", "allowlist", ALLOW, f"'{action}' is allowlisted")

    def check_call(
        self,
        tool: str,
        args: Mapping[str, Any],
        *,
        dry_run_done: bool = False,
        agent_tools: Iterable[str] = (),
    ) -> GuardrailDecision:
        """A tool call by an agent: allowlist (global, then per agent), dry run + key for write tools."""
        if RAW_WRITE.search(tool):
            return _reject("no_raw_write", f"'{tool}' is a shell or raw cluster operation")
        if tool not in self.allowed:
            return _reject("allowlist", f"tool '{tool}' is not on the allowlist")
        per_agent = frozenset(agent_tools)
        if per_agent and tool not in per_agent:
            return _reject("agent_allowlist", f"this agent may not call '{tool}'")
        if tool in self.write_tools:
            if not str(args.get("idempotency_key") or "").strip():
                return _reject("write_needs_key", f"write tool '{tool}' needs an idempotency key")
            if not args.get("dry_run") and not dry_run_done:
                return _reject("write_needs_dry_run", f"write tool '{tool}' needs a dry run first")
        return GuardrailDecision("tool", "allowlist", ALLOW, f"'{tool}' allowed")
