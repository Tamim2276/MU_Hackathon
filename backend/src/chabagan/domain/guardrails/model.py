"""Shared vocabulary of the five guardrail layers (plan 4.16, R16). Standard library only."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

LAYERS = ("input", "tool", "output", "policy", "budget")
ALLOW, REJECT, FLAG = "allow", "reject", "flag"


@dataclass(frozen=True)
class GuardrailDecision:
    """One guard's verdict. `reject` stops the proposal; `flag` keeps it but records a problem."""

    layer: str
    guard: str
    verdict: str
    reason: str

    def as_dict(self) -> dict[str, str]:
        return {"layer": self.layer, "guard": self.guard, "verdict": self.verdict, "reason": self.reason}


@dataclass(frozen=True)
class InjectionFlag:
    """Untrusted text that tried to instruct the AI. It stays evidence text and is never obeyed."""

    source_kind: str  # "log" | "change" | "span"
    source_ref: str
    excerpt: str
    patterns: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_kind": self.source_kind,
            "source_ref": self.source_ref,
            "excerpt": self.excerpt,
            "patterns": list(self.patterns),
        }


@dataclass(frozen=True)
class GuardrailOutcome:
    """Every decision taken on one model output, in layer order, and the cleaned proposal if allowed."""

    allowed: bool
    decisions: tuple[GuardrailDecision, ...]
    proposal: dict[str, Any] | None = None
    flags: tuple[GuardrailDecision, ...] = field(default_factory=tuple)

    @property
    def rejected_by(self) -> GuardrailDecision | None:
        return next((d for d in self.decisions if d.verdict == REJECT), None)

    def as_dict(self) -> dict[str, Any]:
        rejected = self.rejected_by
        return {
            "allowed": self.allowed,
            "rejected_by": rejected.as_dict() if rejected else None,
            "decisions": [d.as_dict() for d in self.decisions],
            "proposal": self.proposal,
        }
