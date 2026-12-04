"""Scenario evidence runs (14D-5, ET-105, Y10 S3): replay A–H in both readings and record what the platform did.

For every scenario of GET /scenarios with a Part I or corrected reading (nothing hard-coded), it runs the same
in-process API walkthrough as the demo (tools/team/walkthrough.py: replay → detect → attribute → plan →
approve → execute → verify → close, stopping where the platform stops), then checks each row against
backend/tests/acceptance/our_labels.json (Appendix A). Disagreements are listed, never hidden.

Writes docs/evidence/raw/scenarios-<UTC timestamp>.json and .md (one row per scenario and reading: detected?,
severity, cause, decision, outcome, matches), stamped with the commit, fixture seeds and Python version.

Run from backend/:
    ./.venv/Scripts/python ../tools/team/evidence_scenarios.py          (Windows)
    .venv/bin/python ../tools/team/evidence_scenarios.py                (Linux / macOS, or `make evidence-scenarios`)
    add scenario letters (e.g. `A H`) to run only those
"""

# ruff: noqa: E501
from __future__ import annotations

import json
import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "docs" / "evidence" / "raw"
LABELS = REPO / "backend" / "tests" / "acceptance" / "our_labels.json"
sys.path[:0] = [str(REPO / "backend"), str(Path(__file__).resolve().parent)]

import walkthrough as w  # noqa: E402

from chabagan.domain.learn.calibration import labels_from  # noqa: E402
from chabagan.domain.learn.scenario_report import build, markdown  # noqa: E402

READINGS = ("part1", "corrected")


def run(only: set[str]) -> dict:
    probe = w._client(w._container())
    entries = [e for e in probe.get("/scenarios").json() if e["reading"] in READINGS]
    todo = sorted({(e["scenario"], e["reading"]) for e in entries if not only or e["scenario"] in only})
    seeds = {r: w._container().get("fixtures").seed(r) for r in READINGS}
    rows = []
    for scenario, reading in todo:
        row = w.walk(scenario, reading)
        row.pop("calls", None)
        rows.append(row)
        print(f"  {scenario} {reading}: {row.get('outcome')}", flush=True)
    labels = labels_from(json.loads(LABELS.read_text(encoding="utf-8")))
    report = build(rows, labels)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True
    ).stdout.strip()
    return {
        "commit": commit,
        "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python": platform.python_version(),
        "seeds": seeds,
        "store": "memory://",
        "labels": str(LABELS.relative_to(REPO)).replace("\\", "/"),
        "method": "in-process API walkthrough per scenario (tools/team/walkthrough.py); worker loops run between calls",
        "summary": {
            "rows": len(report),
            "matching": sum(1 for r in report if r["matches"]),
            "disagreeing": sum(1 for r in report if r["matches"] is False),
            "unlabelled": sum(1 for r in report if r["matches"] is None),
        },
        "rows": report,
        "raw": rows,
    }


def main(only: set[str]) -> None:
    out = run(only)
    stamp = out["at"].replace(":", "").replace("-", "")
    RAW.mkdir(parents=True, exist_ok=True)
    base = RAW / f"scenarios-{stamp}"
    base.with_suffix(".json").write_text(json.dumps(out, indent=2, default=str) + "\n", encoding="utf-8")
    s = out["summary"]
    header = (
        f"# Scenario evidence runs ({out['at']}, commit {out['commit'][:7]})\n\n"
        f"{s['rows']} runs: {s['matching']} match Appendix A, {s['disagreeing']} disagree, "
        f"{s['unlabelled']} unlabelled. Seeds {out['seeds']}; Python {out['python']}; {out['method']}."
    )
    base.with_suffix(".md").write_text(markdown(out["rows"], header), encoding="utf-8")
    print(markdown(out["rows"]))
    print(f"wrote {base.relative_to(REPO)}.json / .md")


if __name__ == "__main__":
    main({a.upper() for a in sys.argv[1:]})
