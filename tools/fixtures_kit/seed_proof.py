"""Seed proof: the platform's behaviour holds on regenerated fixtures and renamed identifiers.

The organisers may run tools/make_fixtures.py with another seed and rename identifiers
("Do not hard-code outcomes for record IDs"). This script does that to us first:

  1. generates each seed (default 7 and 42) with the organisers' generator into a temporary folder,
     runs their two checkers on it (check_fixtures.py, check_cases.py);
  2. makes a renamed copy of the first seed: record IDs (MET-/LOG-/SPN-/CFG-/CHG-), commit SHAs, author
     e-mails, pod names, trace / span / request IDs are all replaced, consistently in every file;
  3. replays every scenario of every set through the same pipeline the worker runs (replay → detect →
     attribute) and, for A–H in both readings, the full API walkthrough (tools/team/walkthrough.py);
  4. compares each set with the committed fixtures (renamed values mapped back first), with the organisers'
     tests/acceptance/cases-part1.json attribution, and with our Appendix A labels.

Nothing here names an expected outcome: the expectations come from the organisers' case file, our labels
file and the committed fixtures' own run.

Run from the repo root:
    backend/.venv/Scripts/python tools/fixtures_kit/seed_proof.py            (Windows)
    backend/.venv/bin/python tools/fixtures_kit/seed_proof.py                (Linux / macOS, `make seed-proof`)
    options: --seeds 7 42   --out DIR (keep the generated sets)   --no-walk (attribution only, faster)
Writes docs/evidence/raw/seed-proof-<UTC date>.md and .json.
"""

# ruff: noqa: E501
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
KIT = Path(__file__).resolve().parent
RAW = REPO / "docs" / "evidence" / "raw"
CASES = REPO / "tests" / "acceptance" / "cases-part1.json"
LABELS = REPO / "backend" / "tests" / "acceptance" / "our_labels.json"
sys.path[:0] = [str(REPO / "backend"), str(REPO / "tools" / "team")]

import walkthrough as w  # noqa: E402

from chabagan.application.usecases.analysis.replay import StartRun  # noqa: E402
from chabagan.domain.learn.calibration import labels_from  # noqa: E402
from chabagan.domain.learn.scenario_report import build  # noqa: E402
from chabagan.entrypoints.worker.loops.attribution import attribute_new  # noqa: E402
from chabagan.entrypoints.worker.loops.detector import detect_all  # noqa: E402

WALK_READINGS = ("part1", "corrected")
TICKS = 10

# ---------------------------------------------------------------- renaming -----------------------------

RECORD_ID = re.compile(r"(?<![A-Za-z0-9])(MET|LOG|SPN|CFG|CHG|EVT)-[A-Za-z0-9]+(?![A-Za-z0-9])")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
POD = re.compile(r"\b([a-z]+(?:-[a-z]+)*)-[0-9a-f]{6,10}-[a-z0-9]{5}\b")
ID_KEYS = {"commit_sha", "sha", "revision", "trace_id", "span_id", "parent_span_id", "request_id"}
KEEP_EMAIL = re.compile(r"^cha-bagan-ops")  # our own bot identity is configuration, not fixture data


def _h(text: str, n: int) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:n]


def _collect(o: Any, out: dict[str, str]) -> None:
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ID_KEYS and isinstance(v, str) and v:
                out.setdefault(v, (_h(v, len(v)) if re.fullmatch(r"[0-9a-f]+", v) else f"rn{_h(v, 6)}"))
            _collect(v, out)
    elif isinstance(o, list):
        for x in o:
            _collect(x, out)


def rename(src: Path, dst: Path) -> dict[str, str]:
    """Copy src to dst with identifiers replaced; return {old: new}."""
    files = sorted(src.rglob("*.json"))
    texts = {f: f.read_text(encoding="utf-8") for f in files}
    mapping: dict[str, str] = {}
    for t in texts.values():
        _collect(json.loads(t), mapping)
        for m in RECORD_ID.finditer(t):
            mapping.setdefault(m.group(0), f"{m.group(1)}-RN{_h(m.group(0), 5).upper()}")
        for e in EMAIL.findall(t):
            if not KEEP_EMAIL.match(e):
                mapping.setdefault(e, f"user-{_h(e, 6)}@renamed.example")
        for m in POD.finditer(t):
            mapping.setdefault(m.group(0), f"{m.group(1)}-{_h(m.group(0), 9)}-{_h('p' + m.group(0), 5)}")
    mapping = {k: v for k, v in mapping.items() if k != v}
    alt = re.compile(
        r"(?<![A-Za-z0-9])("
        + "|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True))
        + r")(?![A-Za-z0-9])"
    )
    for f, t in texts.items():
        out = dst / f.relative_to(src)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(alt.sub(lambda m: mapping[m.group(1)], t), encoding="utf-8")
    return mapping


def unmap(value: Any, inverse: dict[str, str]) -> Any:
    """Map renamed identifiers in a result back to the originals, so results can be compared."""
    if not inverse:
        return value
    if isinstance(value, str):
        return re.sub(
            r"(?<![A-Za-z0-9])(" + "|".join(re.escape(k) for k in sorted(inverse, key=len, reverse=True)) + r")(?![A-Za-z0-9])",
            lambda m: inverse[m.group(1)], value,
        )  # fmt: skip
    if isinstance(value, dict):
        return {k: unmap(v, inverse) for k, v in value.items()}
    if isinstance(value, list):
        return [unmap(v, inverse) for v in value]
    return value


# ---------------------------------------------------------------- running ------------------------------


def fingerprint(fixtures: Path) -> dict[str, dict]:
    """Every scenario and reading of the set: what the attribution loop decided, with the cited change."""
    w.FIXTURES = fixtures
    out: dict[str, dict] = {}
    for e in w._container().get("fixtures").entries():
        c = w._container()
        run_id = c.get("replay").start(StartRun(e.scenario, e.reading)).id
        for _ in range(TICKS):
            c.get("replay").tick(run_id)
        detect_all(c)
        attribute_new(c)
        dets = [d for d in c.get("detections").list(run_id) if d.incident_id]
        key = f"{e.scenario}/{e.reading}"
        if not dets:
            out[key] = {"incident": False}
            continue
        d = next((d for d in dets if d.kind == "burn"), dets[0])
        a = c.get("attributions").latest(d.incident_id) or {}
        change = None
        if a.get("change_ref"):
            item = c.get("evidence_reader").item(run_id, a["change_ref"])["item"]
            change = {
                "sha": getattr(item, "sha", None),
                "author": getattr(getattr(item, "author", None), "id", None),
            }
        out[key] = {
            "incident": True,
            "kinds": sorted({x.kind for x in dets}),
            "decision": a.get("decision"),
            "cause_kind": a.get("cause_kind"),
            "cause": f"{a.get('object_kind')}/{a.get('object_name')}" if a.get("object_name") else None,
            "changes": a.get("changes"),
            "mechanism": a.get("mechanism"),
            "failure_mode": a.get("failure_mode"),
            "change": change,
        }
    return out


def walk_all(fixtures: Path) -> list[dict]:
    w.FIXTURES = fixtures
    entries = w._container().get("fixtures").entries()
    rows = []
    for scenario, reading in sorted({(e.scenario, e.reading) for e in entries if e.reading in WALK_READINGS}):
        row = w.walk(scenario, reading)
        row.pop("calls", None)
        rows.append(row)
    return rows


WALK_FIELDS = ("severity", "decision", "cause", "plan", "final_status", "outcome")


def walk_diff(base: list[dict], other: list[dict], inverse: dict[str, str]) -> list[str]:
    a = {(r["scenario"], r["reading"]): r for r in base}
    out = []
    for r in other:
        r, b = unmap(r, inverse), a.get((r["scenario"], r["reading"]), {})
        out += [
            f"{r['scenario']}/{r['reading']} walk: {f} {b.get(f)!r} -> {r.get(f)!r}"
            for f in WALK_FIELDS
            if b.get(f) != r.get(f)
        ]
    return out


def organiser_checks(fixtures: Path, renamed: bool = False) -> dict[str, str]:
    res = {}
    for name, args in (
        ("check_fixtures", ["--dir", str(fixtures)]),
        ("check_cases", ["--fixtures", str(fixtures)]),
    ):
        p = subprocess.run([sys.executable, str(KIT / f"{name}.py"), *args], capture_output=True, text=True)
        lines = (p.stdout + p.stderr).strip().splitlines()
        if p.returncode == 0:
            res[name] = "OK"
        elif (
            renamed and name == "check_fixtures"
        ):  # it looks records up by their original IDs, so it must miss them
            res[name] = "expected miss: " + "; ".join(x[5:] for x in lines if x.startswith("FAIL"))
        else:
            res[name] = "FAILED: " + lines[-1]
    return res


def case_attribution(fp: dict[str, dict], inverse: dict[str, str]) -> list[str]:
    """tests/acceptance/cases-part1.json attribution blocks against what the platform cited."""
    problems = []
    for c in json.loads(CASES.read_text(encoding="utf-8"))["cases"]:
        want = c.get("attribution")
        if not want:
            continue
        for reading in WALK_READINGS:
            got = unmap(fp.get(f"{c['id']}/{reading}", {}), inverse)
            ch = (got.get("changes") or [{}])[0]
            checks = {
                "object": got.get("cause") == want["object"],
                "field": ch.get("field") == want["field"],
                "change_event": (got.get("change") or {}).get("sha") == want["change_event"],
            }
            if reading == "part1":
                checks |= {
                    "values": (ch.get("previous"), ch.get("current"))
                    == (want["previous_value"], want["current_value"])
                }
            problems += [
                f"{c['id']}/{reading}: {k} differs from cases-part1.json"
                for k, ok in checks.items()
                if not ok
            ]
    return problems


def diff(base: dict[str, dict], other: dict[str, dict], inverse: dict[str, str]) -> list[str]:
    out = []
    for key in sorted(set(base) | set(other)):
        if key not in other or key not in base:
            out.append(f"{key}: only in {'committed' if key in base else 'this set'}")
            continue
        a, b = base[key], unmap(other[key], inverse)
        for f in sorted(set(a) | set(b)):
            if f == "change" and a.get(f) and b.get(f):
                continue  # SHAs and authors are seed data; checked against cases-part1.json instead
            if a.get(f) != b.get(f):
                out.append(f"{key}: {f} {a.get(f)!r} -> {b.get(f)!r}")
    return out


# ---------------------------------------------------------------- report -------------------------------


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", nargs="+", type=int, default=[7, 42])
    ap.add_argument("--out", help="keep the generated sets here (default: a temporary folder)")
    ap.add_argument("--no-walk", action="store_true", help="skip the A-H API walkthroughs")
    args = ap.parse_args()
    work = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix="seed-proof-"))
    labels = labels_from(json.loads(LABELS.read_text(encoding="utf-8")))

    sets: list[tuple[str, Path, dict[str, str]]] = [("committed", REPO / "fixtures", {})]
    for seed in args.seeds:
        d = work / f"seed-{seed}"
        shutil.rmtree(d, ignore_errors=True)
        subprocess.run(
            [sys.executable, str(KIT / "make_fixtures.py"), "--seed", str(seed), "--out", str(d)],
            check=True,
            capture_output=True,
        )
        sets.append((f"seed-{seed}", d, {}))
    first = sets[1][1]
    renamed = work / f"{first.name}-renamed"
    shutil.rmtree(renamed, ignore_errors=True)
    mapping = rename(first, renamed)
    sets.append((renamed.name, renamed, {v: k for k, v in mapping.items()}))

    results: dict[str, Any] = {}
    base_fp: dict[str, dict] = {}
    base_rows: list[dict] = []
    for name, path, inverse in sets:
        print(f"== {name}", flush=True)
        fp = fingerprint(path)
        rows = [] if args.no_walk else walk_all(path)
        report = build([unmap(r, inverse) for r in rows], labels) if rows else []
        if name == "committed":
            base_fp, base_rows = fp, rows
        results[name] = {
            "organiser_checks": organiser_checks(path, renamed=bool(inverse)),
            "scenarios": len(fp),
            "incidents": sum(1 for v in fp.values() if v["incident"]),
            "differences_from_committed": []
            if name == "committed"
            else diff(base_fp, fp, inverse) + walk_diff(base_rows, rows, inverse),
            "cases_part1_attribution": case_attribution(fp, inverse),
            "labels": {
                "rows": len(report),
                "matching": sum(1 for r in report if r["matches"]),
                "disagreeing": [
                    f"{r['scenario']}/{r['reading']}: {'; '.join(r['mismatches'])}"
                    for r in report
                    if r["matches"] is False
                ],
            },
            "fingerprint": fp,
            "walk": rows,
        }
        print(
            f"   {results[name]['organiser_checks']}  differences: {len(results[name]['differences_from_committed'])}",
            flush=True,
        )

    now = datetime.now(UTC)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True
        ).stdout.strip()
    )
    out = {
        "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "commit": commit, "dirty": dirty,
        "python": platform.python_version(), "seeds": args.seeds,
        "renamed": {"from": first.name, "identifiers": len(mapping),
                    "examples": dict(list(sorted(mapping.items()))[:12])},
        "sets": results,
    }  # fmt: skip
    RAW.mkdir(parents=True, exist_ok=True)
    base = RAW / f"seed-proof-{now.strftime('%Y%m%d')}"
    base.with_suffix(".json").write_text(json.dumps(out, indent=2, default=str) + "\n", encoding="utf-8")
    base.with_suffix(".md").write_text(markdown(out), encoding="utf-8")
    print(markdown(out))
    print(f"wrote {base.relative_to(REPO)}.json / .md")
    ok = all(
        not s["differences_from_committed"]
        and not s["cases_part1_attribution"]
        and all(v == "OK" or v.startswith("expected") for v in s["organiser_checks"].values())
        for s in results.values()
    )
    raise SystemExit(0 if ok else 1)


def markdown(out: dict) -> str:
    lines = [
        f"# Seed proof ({out['at']}, commit {out['commit'][:7]}{' + uncommitted changes' if out['dirty'] else ''})",
        "",
        "The organisers' generator (`tools/fixtures_kit/make_fixtures.py`) was run with each seed below; "
        f"a copy of {out['renamed']['from']} had {out['renamed']['identifiers']} identifiers renamed (record IDs, "
        "commit SHAs, author e-mails, pod names, trace / span / request IDs). Every scenario of every set was replayed "
        "through the worker pipeline (replay, detect, attribute) and A–H also through the full API walkthrough. "
        "Each set is compared with the committed fixtures, with `tests/acceptance/cases-part1.json` and with our "
        f"Appendix A labels. Python {out['python']}.",
        "",
        "On the renamed set the organisers' `check_fixtures.py` is expected to miss: it looks change records up by their "
        "original ID and SHA. Their `check_cases.py` (values only) still passes, and so does everything the platform does.",
        "",
        "| Set | check_fixtures | check_cases | Scenarios | Incidents | Differences from committed | cases-part1 attribution | Labels (A–H walk) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, s in out["sets"].items():
        lab = s["labels"]
        lines.append(
            f"| {name} | {s['organiser_checks']['check_fixtures']} | {s['organiser_checks']['check_cases']} | {s['scenarios']} | "
            f"{s['incidents']} | {len(s['differences_from_committed']) or 'none'} | "
            f"{'agrees' if not s['cases_part1_attribution'] else len(s['cases_part1_attribution'])} | "
            f"{lab['matching']}/{lab['rows']} match{'' if not lab['disagreeing'] else ', ' + str(len(lab['disagreeing'])) + ' disagree'} |"
        )
    lines += ["", "## Renamed identifiers (examples)", "", "| Original | Renamed |", "|---|---|"]
    lines += [f"| `{k}` | `{v}` |" for k, v in out["renamed"]["examples"].items()]
    for name, s in out["sets"].items():
        notes = s["differences_from_committed"] + s["cases_part1_attribution"] + s["labels"]["disagreeing"]
        if notes:
            lines += ["", f"## {name}: listed, not hidden", ""] + [f"- {n}" for n in notes]
    base = out["sets"]["committed"]["fingerprint"]
    lines += ["", "## What the platform decided (committed fixtures; every other set is compared with this)", "",
              "| Scenario | Decision | Cause | Mechanism |", "|---|---|---|---|"]  # fmt: skip
    for k, v in sorted(base.items()):
        lines.append(
            f"| {k} | {v.get('decision') or 'no incident'} | {v.get('cause') or '-'} | {v.get('mechanism') or '-'} |"
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
