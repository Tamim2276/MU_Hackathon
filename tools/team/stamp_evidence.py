#!/usr/bin/env python3
"""Record the environment an evidence run used (A10, 14D-2). Standard library only.

Writes docs/evidence/raw/environment-<UTC timestamp>.json with: commit (and whether the tree was dirty),
fixture seed, OS, Python / Node / Docker / docker compose versions, and SHA-256 of the lock files — the
"frozen commit, seed, environment, dependencies" that every Rules of Evidence entry points to.

  python tools/team/stamp_evidence.py                 # seed "default" (the organiser's fixtures)
  python tools/team/stamp_evidence.py --seed 7        # when the fixtures were regenerated with --seed 7
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
LOCKS = ("backend/requirements.lock", "frontend/package-lock.json")


def run(cmd: list[str]) -> str | None:
    try:
        out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (out.stdout or out.stderr).strip()
    return text.splitlines()[0] if out.returncode == 0 and text else None


def sha256(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stamp(seed: str) -> dict[str, Any]:
    return {
        "measured_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "commit": run(["git", "rev-parse", "HEAD"]),
        "dirty": bool(run(["git", "status", "--porcelain"])),
        "branch": run(["git", "rev-parse", "--abbrev-ref", "HEAD"]),
        "fixture_seed": seed,
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "python": platform.python_version(),
        "node": run(["node", "--version"]),
        "docker": run(["docker", "--version"]),
        "docker_compose": run(["docker", "compose", "version"]),
        "lock_files_sha256": {name: sha256(ROOT / name) for name in LOCKS},
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", default="default")
    ap.add_argument("--out", default=str(ROOT / "docs" / "evidence" / "raw"))
    a = ap.parse_args()
    doc = stamp(a.seed)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"environment-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(f"commit {doc['commit']} (dirty={doc['dirty']}) -> {path}")


if __name__ == "__main__":
    main()
