"""Attribution (BUILD_PLAN 4.5): the full answer to "what caused this incident", with its evidence."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from chabagan.domain.attribution.evidence import EvidenceItem
from chabagan.domain.attribution.ranking import AttributionDecision, FieldChange, RuledOut

ATTRIBUTION_STATUSES = ("proposed", "confirmed", "corrected", "declined")


@dataclass(frozen=True)
class Attribution:
    id: str | None
    incident_id: str
    run_id: str
    status: str  # ATTRIBUTION_STATUSES
    decision: str  # "ATTRIBUTED" | "NEEDS_REVIEW" | "UNATTRIBUTED"
    cause_kind: str  # "change" | "pod" | "dependency" | "none"
    object_kind: str | None
    object_name: str | None
    changes: list[FieldChange]
    change_ref: str | None
    change_refs: list[str]
    failure_mode: str
    mechanism: str | None
    support: str  # "supported" | "correlated" | "insufficient"
    evidence: list[EvidenceItem]
    ruled_out: list[RuledOut]
    missing: list[str]
    sources_searched: list[str]
    reason: str
    narrative: str
    unresolved: list[str]
    produced_by: str  # reasoning adapter that answered the AI calls ("rules", "gemini-live", ...)
    influenced_by: list[str] = field(default_factory=list)
    intent: dict[str, Any] = field(default_factory=dict)
    owner: dict[str, Any] = field(default_factory=dict)
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    injections: list[str] = field(default_factory=list)  # evidence refs whose text tried to instruct the AI
    as_of: datetime | None = None
    service: str | None = None
    mechanisms: list[str] = field(default_factory=list)  # catalogue ids of the claim (or top alternative)
    plan_request: dict[str, Any] = field(default_factory=dict)  # body for POST /incidents/{id}/plans

    @property
    def target(self) -> str | None:
        return f"{self.object_kind}/{self.object_name}" if self.object_kind and self.object_name else None

    def with_id(self, attribution_id: str) -> Attribution:
        return replace(self, id=attribution_id)


def subject_of(decision: AttributionDecision) -> tuple[str | None, str | None, list[FieldChange]]:
    """(object kind, object name, field changes) for any kind of cause, so the incident always names one."""
    if decision.claim:
        kind, _, name = decision.claim.object.partition("/")
        return kind, name, list(decision.claim.changes)
    if decision.cause_kind == "pod" and decision.subject:
        return "Pod", decision.subject, [FieldChange("status.ready", "true", "false")]
    if decision.cause_kind == "dependency" and decision.subject:
        return "Dependency", decision.subject, [FieldChange("saturation", None, "saturated")]
    return None, None, []


def downgrade(decision: AttributionDecision, why: str) -> AttributionDecision:
    """A supported claim the evidence does not fully back becomes "correlated" and needs review."""
    if decision.status != "ATTRIBUTED" or decision.claim is None:
        return decision
    return replace(
        decision,
        status="NEEDS_REVIEW",
        support="correlated",
        claim=None,
        alternatives=[decision.claim, *decision.alternatives],
        reason=f"correlated with {decision.claim.object}, but {why}: not called the cause",
        notes=[*decision.notes, why],
    )
