"""IncidentCommand (driving) port (plan 4.6): used by the API, the worker and the agent tools.

Types owned by Yeaser (IndicatorSnapshot, Attribution, Impact, SeverityDecision) and by later
R tasks (Plan, PlannedAction, Verification, ExecutionResult) are typed `Any` until they exist.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class Detection:  # produced by Yeaser's detector
    run_id: str
    service: str
    kind: str  # "burn" | "canary" | "pod_health" | "latency" | "merchant" | "no_data" | "config_anomaly"
    group_key: str
    subject: str | None  # e.g. pod name, merchant id, route
    snapshot: Any  # IndicatorSnapshot
    severity_hint: str
    summary: str
    related_alerts: list[str]


class IncidentCommand(Protocol):
    def report_detection(self, d: Detection) -> str: ...  # opens or updates an incident; returns incident id
    def record_indicator(self, incident_id: str, snapshot: Any) -> None: ...
    def propose_attribution(self, incident_id: str, a: Any, actor: str) -> str: ...
    def confirm_attribution(self, incident_id: str, actor: str, role: str, note: str) -> None: ...
    def correct_attribution(
        self, incident_id: str, corrected: Any, actor: str, role: str, rationale: str
    ) -> str: ...
    def decline_attribution(self, incident_id: str, reason: str, missing: list[str], actor: str) -> None: ...
    def record_impact(self, incident_id: str, impact: Any, severity: Any, actor: str) -> None: ...
    def change_severity(self, incident_id: str, level: str, reason: str, actor: str, role: str) -> None: ...
    def propose_plan(self, incident_id: str, plan: Any, actor: str) -> str: ...
    def edit_plan(
        self, plan_id: str, new_actions: list[Any], actor: str, role: str, rationale: str
    ) -> str: ...
    def decide_approval(
        self,
        plan_id: str,
        action_id: str | None,
        decision: str,
        args_hash: str,
        actor: str,
        role: str,
        rationale: str,
    ) -> None: ...
    def execute_action(
        self, incident_id: str, action_id: str, idempotency_key: str, actor: str, role: str
    ) -> Any: ...
    def record_verification(self, incident_id: str, v: Any, actor: str) -> None: ...
    def close(self, incident_id: str, actor: str, role: str, note: str) -> None: ...
    def reopen(self, incident_id: str, actor: str, role: str, reason: str) -> None: ...
    def escalate(self, incident_id: str, reason: str, actor: str) -> None: ...
    def resume(self, incident_id: str, actor: str, role: str, reason: str) -> None: ...
    def back_to_review(self, incident_id: str, question: str, actor: str) -> None: ...
