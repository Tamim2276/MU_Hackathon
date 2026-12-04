"""Calibration (R14, plan 4.15): is the platform right when it names a cause, and when it declines to?

attribution precision    correct attributions / attributions made
correct abstention       abstentions that were right / all abstentions
evidence-path validity   evidence links that resolve / all links

Ground truth, strongest first: an operator's confirmation or correction of that incident, then our labels
file (`backend/tests/acceptance/our_labels.json`, the scenario expectations of Appendix A). An attribution
with neither is reported as unlabelled and left out of the ratios; nothing is guessed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

ATTRIBUTED = "ATTRIBUTED"
EXPECTS = ("attributed", "abstain")


@dataclass(frozen=True)
class Label:
    """What a scenario run must show: a named cause (kind + name) or an honest abstention."""

    key: str  # "<scenario>/<reading>"
    expect: str  # EXPECTS
    object_kind: str | None = None
    object_name: str | None = None
    name_is_prefix: bool = False  # e.g. a pod whose generated suffix changes with the seed
    severity: str | None = None
    plan: str | None = None  # plan status right after planning: awaiting_approval / refused / ...
    final_status: str | None = None  # where the incident stops: RESOLVED / ESCALATED / ...
    note: str = ""

    @classmethod
    def from_mapping(cls, key: str, raw: Mapping[str, Any]) -> Label:
        expect = str(raw.get("expect", ""))
        if expect not in EXPECTS:
            raise ValueError(f"label {key}: expect must be one of {EXPECTS}")
        return cls(
            key=key,
            expect=expect,
            object_kind=raw.get("object_kind"),
            object_name=raw.get("object_name"),
            name_is_prefix=bool(raw.get("name_is_prefix", False)),
            severity=raw.get("severity"),
            plan=raw.get("plan"),
            final_status=raw.get("final_status"),
            note=str(raw.get("note", "")),
        )

    def names(self, kind: str | None, name: str | None) -> bool:
        if self.expect != "attributed" or not name:
            return False
        if self.object_kind and (kind or "").lower() != self.object_kind.lower():
            return False
        want = self.object_name or ""
        return name.startswith(want) if self.name_is_prefix else name == want


def labels_from(raw: Mapping[str, Any]) -> dict[str, Label]:
    return {k: Label.from_mapping(k, v) for k, v in (raw.get("labels") or {}).items()}


@dataclass(frozen=True)
class Judged:
    """One attribution against its ground truth."""

    incident_id: str
    key: str | None  # scenario/reading of the run
    decision: str
    predicted: str | None  # "Kind/name"
    truth: str  # "operator" | "label" | "none"
    correct: bool | None  # None = no ground truth
    reason: str = ""

    @property
    def abstained(self) -> bool:
        return self.decision != ATTRIBUTED


def judge(
    incident_id: str,
    key: str | None,
    attribution: Mapping[str, Any],
    label: Label | None,
    operator: str | None = None,  # "confirmed" | "corrected" | None
) -> Judged:
    decision = str(attribution.get("decision") or "")
    kind, name = attribution.get("object_kind"), attribution.get("object_name")
    predicted = f"{kind}/{name}" if name else None
    if operator in ("confirmed", "corrected"):
        ok = operator == "confirmed" and decision == ATTRIBUTED
        why = "operator confirmed the cause" if ok else f"operator {operator} the attribution"
        return Judged(incident_id, key, decision, predicted, "operator", ok, why)
    if label is None:
        return Judged(
            incident_id, key, decision, predicted, "none", None, "no operator decision and no label"
        )
    if decision == ATTRIBUTED:
        ok = label.names(kind, name)
        want = "an abstention" if label.expect == "abstain" else f"{label.object_kind}/{label.object_name}"
        return Judged(incident_id, key, decision, predicted, "label", ok, f"label expects {want}")
    ok = label.expect == "abstain"
    return Judged(incident_id, key, decision, predicted, "label", ok, f"label expects {label.expect}")


def _ratio(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def calibrate(judged: Iterable[Judged], links: Iterable[tuple[str, str, bool]]) -> dict[str, Any]:
    """`links`: (incident_id, evidence ref, resolves?) for every evidence link of every attribution."""
    rows = list(judged)
    labelled = [j for j in rows if j.correct is not None]
    made = [j for j in labelled if not j.abstained]
    held = [j for j in labelled if j.abstained]
    link_rows = list(links)
    ok_links = sum(1 for *_, ok in link_rows if ok)
    return {
        "attribution_precision": {
            "value": _ratio(sum(j.correct for j in made), len(made)),
            "correct": sum(1 for j in made if j.correct),
            "attributions": len(made),
        },
        "correct_abstention": {
            "value": _ratio(sum(j.correct for j in held), len(held)),
            "correct": sum(1 for j in held if j.correct),
            "abstentions": len(held),
        },
        "evidence_path_validity": {
            "value": _ratio(ok_links, len(link_rows)),
            "resolved": ok_links,
            "links": len(link_rows),
            "broken": [f"{i}:{ref}" for i, ref, ok in link_rows if not ok],
        },
        "judged": [j.__dict__ for j in rows],
        "unlabelled": sum(1 for j in rows if j.correct is None),
        "ground_truth": "operator confirmations/corrections first, then our labels file (Appendix A)",
    }
