"""Reasoning port (plan 4.6): every adapter returns RAW text; GuardedReasoning validates it.

Request shapes for the four AI calls Yeaser's attribution makes (plan 4.9 table).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class LogLineIn:
    ref: str
    message: str  # untrusted text
    response_flags: str | None = None  # structured Envoy flag when present (UO, UH, UT, URX, UC, RL)
    service: str | None = None


@dataclass(frozen=True)
class LogClassificationRequest:
    run_id: str
    lines: list[LogLineIn]


@dataclass(frozen=True)
class IntentRequest:
    run_id: str
    change_ref: str
    message: str  # untrusted commit message
    author_kind: str  # human | bot | service_account | unknown
    age_minutes: float
    emergency_pattern: str
    is_emergency: bool = False
    corrections: list[tuple[str, str, str]] = field(default_factory=list)  # (regex, intent, correction id)


@dataclass(frozen=True)
class SpanIn:
    ref: str
    service: str
    kind: str  # SERVER | CLIENT
    peer_service: str | None
    status: str  # ok | error
    response_flags: str | None = None


@dataclass(frozen=True)
class OwnerRequest:
    run_id: str
    spans: list[SpanIn]


@dataclass(frozen=True)
class NarrativeRequest:
    run_id: str
    facts: dict[str, Any]


@dataclass(frozen=True)
class ReasoningResult:
    adapter: str
    model: str | None
    raw_text: str  # exactly what came back; kept for audit, never executed
    normalized_text: str  # JSON text; the output guardrail validates THIS
    ok: bool
    error: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    duration_ms: int = 0
    fallback_from: str | None = None


class Reasoning(Protocol):
    name: str  # "llm" | "rules" | "fault"

    def classify_logs(self, req: LogClassificationRequest) -> ReasoningResult: ...
    def judge_intent(self, req: IntentRequest) -> ReasoningResult: ...
    def correlate_owner(self, req: OwnerRequest) -> ReasoningResult: ...
    def narrate(self, req: NarrativeRequest) -> ReasoningResult: ...
