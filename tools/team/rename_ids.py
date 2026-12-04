#!/usr/bin/env python3
"""Rewrite record ids, commit SHAs and author names in a fixtures folder (ET-16, `make test-renamed`).

Judges may rename identifiers, so the platform must behave the same on a renamed copy. This rewrites:
  - MET-/LOG-/SPN-/CFG-/EVT- record ids   (MET-A4 -> MET-R4K2 …)
  - commit SHAs / revisions               (a41f9c2 -> 3be08d1 …)
  - author / merger / actor / user names  (farhana.akter@kolapata.example -> person-07@renamed.example …)
Every occurrence of a value is replaced consistently across one file, so references stay intact. Values are
deterministic for a given --seed. Structure, numbers and timestamps are untouched.

    python tools/team/rename_ids.py fixtures /tmp/fx-renamed [--seed 7]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

ID_RE = re.compile(r"\b(MET|LOG|SPN|CFG|EVT)-[A-Za-z0-9]+\b")
SHA_KEYS = ("commit_sha", "sha", "revision")
PERSON_KEYS = ("author", "merged_by", "actor", "user")
SPECIAL = re.compile(r"^(system:|ci-|.*\bbot\b|TEAM-)")


def _digest(seed: int, kind: str, value: str, n: int) -> str:
    return hashlib.sha256(f"{seed}:{kind}:{value}".encode()).hexdigest()[:n]


def _collect(node: Any, shas: set[str], people: set[str], humans: set[str]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if k in SHA_KEYS and isinstance(v, str) and re.fullmatch(r"[0-9a-f]{6,40}", v):
                shas.add(v)
            elif k in PERSON_KEYS and isinstance(v, str) and "@" in v:
                people.add(v)
            elif k == "human_principals" and isinstance(v, list):
                humans.update(x for x in v if isinstance(x, str))
            else:
                _collect(v, shas, people, humans)
    elif isinstance(node, list):
        for x in node:
            _collect(x, shas, people, humans)


def _person(seed: int, value: str) -> str:
    """Keep the *kind* readable by rule (bot stays bot, service account stays service account)."""
    local, _, _domain = value.partition("@")
    tag = _digest(seed, "person", value, 6)
    if re.search(r"(^|[-_.\[])bot(\]|[-_.]|$)", local, re.I):
        return f"build-bot-{tag}@renamed.example"
    return f"person-{tag}@renamed.example"


def rename_text(text: str, seed: int) -> str:
    data = json.loads(text)
    shas: set[str] = set()
    people: set[str] = set()
    humans: set[str] = set()
    _collect(data, shas, people, humans)
    people |= {h for h in humans if "@" in h}
    mapping: dict[str, str] = {}
    for m in sorted({x.group(0) for x in ID_RE.finditer(text)}):
        prefix, _, _ = m.partition("-")
        mapping[m] = f"{prefix}-R{_digest(seed, 'id', m, 5).upper()}"
    for s in sorted(shas):
        mapping[s] = _digest(seed, "sha", s, len(s))
    for p in sorted(people):
        if not SPECIAL.match(p):
            mapping[p] = _person(seed, p)
    if not mapping:
        return text
    pattern = re.compile("|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True)))
    return pattern.sub(lambda mt: mapping[mt.group(0)], text)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=Path)
    ap.add_argument("dst", type=Path)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    if args.dst.exists():
        shutil.rmtree(args.dst)
    for path in sorted(args.src.rglob("*")):
        rel = path.relative_to(args.src)
        out = args.dst / rel
        if path.is_dir():
            out.mkdir(parents=True, exist_ok=True)
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".json" and path.name != "index.json":
            out.write_text(rename_text(path.read_text(encoding="utf-8"), args.seed), encoding="utf-8")
        else:
            shutil.copy2(path, out)
    print(f"renamed copy written to {args.dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
