"""GET /calibration (R14, Y10 S1): precision, correct abstention and evidence-path validity, measured.

Every stored attribution (latest per incident) is judged against the operator's decision on that incident
if there is one, otherwise against the label of its scenario run. Every evidence link is resolved through
the same evidence reader the UI uses, so a broken link counts against us.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from chabagan.application.ports.analysis import AttributionStore
from chabagan.application.ports.telemetry import RunRepository
from chabagan.domain.learn.calibration import Judged, Label, calibrate, judge
from chabagan.domain.shared.errors import DomainError

# (event type, payload) of an incident's history; the operator's confirm / correct decisions live there
Feedback = Callable[[str], Iterable[tuple[str, Mapping[str, Any]]]]


class Calibration:
    def __init__(
        self,
        attributions: AttributionStore,
        runs: RunRepository,
        evidence: Any,  # EvidenceReader: item(run_id, ref) raises when the link does not resolve
        labels: Callable[[], Mapping[str, Label]],
        feedback: Feedback | None = None,
    ) -> None:
        self.attributions = attributions
        self.runs = runs
        self.evidence = evidence
        self.labels = labels
        self.feedback = feedback

    def _operator(self, incident_id: str) -> str | None:
        if self.feedback is None:
            return None
        verdict = None
        for event_type, _ in self.feedback(incident_id):
            if event_type == "attribution_confirmed":
                verdict = "confirmed"
            elif event_type == "attribution_corrected":
                verdict = "corrected"  # the last decision wins (a correction after a confirmation)
        return verdict

    def _key(self, run_id: str) -> str | None:
        run = self.runs.get(run_id)
        return f"{run.scenario}/{run.reading}" if run is not None else None

    def _resolves(self, run_id: str, ref: str) -> bool:
        try:
            self.evidence.item(run_id, ref)
            return True
        except (DomainError, KeyError, ValueError):
            return False

    def measure(self, run_id: str | None = None) -> dict[str, Any]:
        latest: dict[str, dict[str, Any]] = {}
        for a in self.attributions.list(run_id):
            latest[str(a.get("incident_id"))] = a  # stored in order: the last one is the current one
        labels = self.labels()
        judged: list[Judged] = []
        links: list[tuple[str, str, bool]] = []
        for incident_id, a in sorted(latest.items()):
            rid = str(a.get("run_id"))
            key = self._key(rid)
            judged.append(judge(incident_id, key, a, labels.get(key or ""), self._operator(incident_id)))
            for item in a.get("evidence") or []:
                ref = item.get("ref")
                if ref:
                    links.append((incident_id, str(ref), self._resolves(rid, str(ref))))
        return {"run_id": run_id, "labels": len(labels)} | calibrate(judged, links)
