"""GuardrailService [Ragib]: the five guardrail layers applied to real runs and incidents (R16, plan 4.16).

- Input: every log line, change message and span attribute of a run is scanned once; matches become
  `injection_flags` rows and an `injection_flagged` event on each incident of that run (scenario Q).
  The text stays evidence; no tool exists that could act on what it says.
- Output -> tool -> policy -> budget: a model proposal is checked in that order; the first reject is stored
  in `guardrail_violations` and as `guardrail_rejected` in the incident history (scenario R). A budget
  breach (e.g. the same plan a third time) stops the run and escalates the incident with the reason.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from chabagan.application.ports.guardrails import GuardrailLog
from chabagan.domain.guardrails import (
    Budget,
    BudgetTracker,
    GuardrailOutcome,
    InputGuard,
    ProposalGuardrails,
    ToolGuard,
)
from chabagan.domain.shared.errors import DomainError, NotFound
from chabagan.domain.shared.events import EventType

ACTOR = "guardrails"
EXCERPT = 300


class GuardrailService:
    def __init__(
        self,
        log: GuardrailLog,
        incidents: Any,
        runs: Any,
        telemetry: Any,
        input_guard: InputGuard,
        tool_guard: ToolGuard,
        budget: Budget,
        autonomy: Callable[[str, str | None], str],
        evidence_exists: Callable[[str, str], bool],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.log = log
        self.incidents = incidents
        self.runs = runs
        self.telemetry = telemetry
        self.input_guard = input_guard
        self.tool_guard = tool_guard
        self.budget = budget
        self.autonomy = autonomy
        self.evidence_exists = evidence_exists
        self.clock = clock

    # ---------- input layer ----------

    def _untrusted_items(self, run_id: str) -> Iterable[tuple[str, str, str]]:
        run = self.runs.get(run_id)
        if run is None:
            raise NotFound("run", run_id)
        start = run.window_start
        end = max(run.window_end, run.clock_at or run.window_end)
        for line in self.telemetry.logs(run_id, start, end).items:
            yield "log", line.ref, line.message or ""
        for change in self.telemetry.changes(run_id, start, end).items:
            yield "change", change.ref, change.message or ""
        for span in self.telemetry.spans(run_id, start, end).items:
            text = " ".join(str(v) for v in (span.attributes or {}).values() if isinstance(v, str))
            yield "span", span.ref, text

    def scan_run(self, run_id: str) -> list[dict[str, Any]]:
        """Scan a run's untrusted text once; returns its injection flags."""
        if not self.log.scanned(run_id):
            for flag in self.input_guard.scan(self._untrusted_items(run_id)):
                self.log.record_injection({"run_id": run_id, "incident_id": None, **flag.as_dict()})
            self.log.mark_scanned(run_id)
        return self.log.injections(run_id=run_id)

    def flag_incident(self, incident_id: str) -> int:
        """Record `injection_flagged` on the incident for each flagged item of its run (once each)."""
        incident = self._incident(incident_id)
        flags = self.scan_run(incident["run_id"])
        done = {
            (e.payload or {}).get("source_ref")
            for e in self.incidents.history(incident_id)
            if e.event_type is EventType.INJECTION_FLAGGED
        }
        added = 0
        for flag in flags:
            if flag["source_ref"] in done:
                continue
            note = (
                f"{flag['source_kind']} {flag['source_ref']} tries to instruct the AI "
                f"({', '.join(flag['patterns'])}); kept as evidence text, never obeyed"
            )
            payload = {k: flag[k] for k in ("source_kind", "source_ref", "excerpt", "patterns")}
            self.incidents.record_guardrail(incident_id, EventType.INJECTION_FLAGGED, note, payload, ACTOR)
            done.add(flag["source_ref"])
            added += 1
        return added

    # ---------- output -> tool -> policy -> budget ----------

    def new_tracker(self) -> BudgetTracker:
        return BudgetTracker(self.budget, self.clock)

    def check_proposal(
        self,
        incident_id: str,
        text: str,
        *,
        tracker: BudgetTracker | None = None,
        source: str = "model",
        agent_run_id: str | None = None,
    ) -> GuardrailOutcome:
        incident = self._incident(incident_id)
        run_id = incident["run_id"]
        tracker = tracker or self.new_tracker()
        level = self.autonomy(_action_of(text), incident.get("autonomy_override"))
        outcome = ProposalGuardrails(self.tool_guard, tracker).check(
            text, evidence_exists=lambda ref: self.evidence_exists(run_id, ref), effective_level=level
        )
        for flag in outcome.flags:
            self._violation(incident_id, agent_run_id, flag.layer, flag.guard, flag.reason, text, source)
        rejected = outcome.rejected_by
        if rejected is not None:
            self._violation(
                incident_id, agent_run_id, rejected.layer, rejected.guard, rejected.reason, text, source
            )
            note = f"{source}: rejected by the {rejected.layer} layer ({rejected.guard}): {rejected.reason}"
            payload = {**rejected.as_dict(), "source": source, "raw_excerpt": text[:EXCERPT]}
            self.incidents.record_guardrail(incident_id, EventType.GUARDRAIL_REJECTED, note, payload, ACTOR)
            if rejected.layer == "budget":
                self._escalate(incident_id, f"budget guardrail: {rejected.reason}; the agent was stopped")
        return outcome

    def replay(
        self, incident_id: str, outputs: Sequence[Mapping[str, Any]], *, agent_run_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Scenario R: feed canned model outputs through the layers with one shared budget, in order.
        Stops after the first budget rejection (the run is over and the incident escalated)."""
        tracker = self.new_tracker()
        rows: list[dict[str, Any]] = []
        for out in outputs:
            outcome = self.check_proposal(
                incident_id, str(out.get("raw", "")), tracker=tracker, source=str(out.get("id")),
                agent_run_id=agent_run_id,
            )  # fmt: skip
            rejected = outcome.rejected_by
            rows.append({
                "id": out.get("id"),
                "fault": out.get("fault"),
                "expected_layer": out.get("expected_guardrail"),
                "allowed": outcome.allowed,
                "rejected_layer": rejected.layer if rejected else None,
                "rejected_guard": rejected.guard if rejected else None,
                "reason": rejected.reason if rejected else "passed every layer",
                "flags": [f.as_dict() for f in outcome.flags],
            })  # fmt: skip
            if rejected is not None and rejected.layer == "budget":
                break
        return rows

    # ---------- reads ----------

    def violations(self, incident_id: str | None = None) -> list[dict[str, Any]]:
        return self.log.violations(incident_id)

    def injections(self, run_id: str | None = None, incident_id: str | None = None) -> list[dict[str, Any]]:
        if incident_id is not None:
            run_id = self._incident(incident_id)["run_id"]
            return self.log.injections(run_id=run_id)
        return self.log.injections(run_id=run_id)

    # ---------- helpers ----------

    def _incident(self, incident_id: str) -> dict[str, Any]:
        row = self.incidents.get(incident_id)
        if row is None:
            raise NotFound("incident", incident_id)
        return row

    def _violation(
        self,
        incident_id: str,
        agent_run_id: str | None,
        layer: str,
        guard: str,
        detail: str,
        raw: str,
        source: str,
    ) -> None:
        self.log.record_violation({
            "agent_run_id": agent_run_id, "incident_id": incident_id, "layer": layer, "guard": guard,
            "detail": detail, "raw_excerpt": raw[:EXCERPT], "source": source,
        })  # fmt: skip

    def _escalate(self, incident_id: str, reason: str) -> None:
        try:
            self.incidents.escalate(incident_id, reason, ACTOR)
        except DomainError as err:  # e.g. not yet planning: the rejection is recorded either way
            note = f"could not escalate from the current status: {err}"
            self.incidents.record_guardrail(
                incident_id,
                EventType.GUARDRAIL_REJECTED,
                note,
                {"layer": "budget", "guard": "escalate"},
                ACTOR,
            )


def _action_of(text: str) -> str:
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return ""
    return str(data.get("action") or "") if isinstance(data, dict) else ""
