"""Scenario evidence report (14D-5, ET-105): one row per scenario run, checked against its label.

A row is what the platform did when the scenario was replayed (detected?, severity, cause, decision,
outcome); the label is what Appendix A says it must do. Every check that disagrees is listed, never
hidden, so the report is honest about partial matches.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from chabagan.domain.learn.calibration import ATTRIBUTED, Label

COLUMNS = ("scenario", "reading", "detected", "severity", "cause", "decision", "outcome", "matches")


def check(row: Mapping[str, Any], label: Label | None) -> dict[str, Any]:
    """The row plus `matches` (all checks agree) and `mismatches` (what disagreed, with both values)."""
    detected = bool(row.get("incident"))
    cause = row.get("cause")
    kind, _, name = (cause or "").partition("/")
    out = {
        "scenario": row.get("scenario"),
        "reading": row.get("reading"),
        "detected": detected,
        "severity": row.get("severity"),
        "cause": cause,
        "attribution": row.get("decision"),
        "decision": row.get("plan"),
        "plan": row.get("plan"),
        "final_status": row.get("final_status"),
        "outcome": row.get("outcome"),
    }
    if label is None:
        return out | {"matches": None, "mismatches": ["no label for this scenario"], "expected": None}
    miss: list[str] = []
    if not detected:
        miss.append("no incident was opened")
    if label.expect == "attributed":
        if row.get("decision") != ATTRIBUTED or not label.names(kind or None, name or None):
            miss.append(f"cause: expected {label.object_kind}/{label.object_name}, got {cause or 'none'}")
    elif row.get("decision") == ATTRIBUTED:
        miss.append(f"cause: expected an abstention, got {cause}")
    for key, want in (
        ("severity", label.severity),
        ("plan", label.plan),
        ("final_status", label.final_status),
    ):
        if want is not None and row.get(key) != want:
            miss.append(f"{key}: expected {want}, got {row.get(key)}")
    expected = {
        "cause": f"{label.object_kind}/{label.object_name}" if label.expect == "attributed" else "abstain",
        "severity": label.severity,
        "plan": label.plan,
        "final_status": label.final_status,
        "note": label.note,
    }
    return out | {"matches": not miss, "mismatches": miss, "expected": expected}


def build(rows: Iterable[Mapping[str, Any]], labels: Mapping[str, Label]) -> list[dict[str, Any]]:
    checked = [check(r, labels.get(f"{r.get('scenario')}/{r.get('reading')}")) for r in rows]
    return sorted(checked, key=lambda r: (str(r["reading"]), str(r["scenario"])))


def markdown(rows: Iterable[Mapping[str, Any]], header: str = "") -> str:
    lines = [header, ""] if header else []
    lines += ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    for r in rows:
        match = {True: "yes", False: "NO", None: "unlabelled"}[r.get("matches")]
        cells = [str(r.get(c) if c != "matches" else match) for c in COLUMNS]
        lines.append("| " + " | ".join(cell.replace("|", "/") for cell in cells) + " |")
    misses = [(r, m) for r in rows for m in (r.get("mismatches") or []) if r.get("matches") is False]
    if misses:
        lines += ["", "**Disagreements with Appendix A**", ""]
        lines += [f"- {r['scenario']} ({r['reading']}): {m}" for r, m in misses]
    return "\n".join(lines) + "\n"
