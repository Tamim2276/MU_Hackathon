#!/usr/bin/env python3
"""Measure the platform's own API latency (BUILD_PLAN 14B-4, ET-104). Standard library only.

Every result states route, percentile, concurrency, duration and method, and is written to
docs/evidence/raw/latency-<UTC timestamp>.json with the commit it ran on.

  python tools/team/measure_latency.py                                  # GET /incidents via nginx :8080
  python tools/team/measure_latency.py --base http://localhost:8000 --concurrency 10 --seconds 60
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def percentile(sorted_ms: list[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0..100) of already sorted values."""
    if not sorted_ms:
        return None
    rank = max(1, math.ceil(q / 100 * len(sorted_ms)))
    return round(sorted_ms[rank - 1], 2)


def summarize(
    latencies_ms: list[float],
    failed: int,
    *,
    base: str,
    route: str,
    method: str,
    concurrency: int,
    seconds: float,
    role: str,
) -> dict[str, Any]:
    ordered = sorted(latencies_ms)
    total = len(ordered) + failed
    return {
        "route": route,
        "method": method,
        "base_url": base,
        "concurrency": concurrency,
        "duration_s": round(seconds, 1),
        "requests": total,
        "succeeded": len(ordered),
        "failed": failed,
        "throughput_rps": round(total / seconds, 2) if seconds > 0 else None,
        "percentiles_ms": {
            "p50": percentile(ordered, 50),
            "p95": percentile(ordered, 95),
            "p99": percentile(ordered, 99),
        },
        "measurement": (
            f"{concurrency} closed-loop clients each sending {method} {route} back to back "
            f"for {seconds:.0f} s through {base}, header X-Role: {role}; "
            "latency = wall time from send to full response body; "
            "a non-2xx status or a network error counts as failed and is left out of the percentiles"
        ),
    }


def run(base: str, route: str, concurrency: int, seconds: float, role: str) -> dict[str, Any]:
    url = base.rstrip("/") + route
    latencies: list[float] = []
    failed = 0
    lock = threading.Lock()
    deadline = time.monotonic() + seconds

    def client() -> None:
        nonlocal failed
        while time.monotonic() < deadline:
            req = urllib.request.Request(url, headers={"X-Role": role, "X-Actor": f"demo-{role}"})
            started = time.perf_counter()
            try:
                with urllib.request.urlopen(req, timeout=10) as res:
                    res.read()
                    ok = 200 <= res.status < 300
            except (urllib.error.URLError, OSError):
                ok = False
            ms = (time.perf_counter() - started) * 1000
            with lock:
                if ok:
                    latencies.append(ms)
                else:
                    failed += 1

    threads = [threading.Thread(target=client, daemon=True) for _ in range(concurrency)]
    started = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return summarize(
        latencies,
        failed,
        base=base,
        route=route,
        method="GET",
        concurrency=concurrency,
        seconds=time.monotonic() - started,
        role=role,
    )


def stamp() -> dict[str, Any]:
    try:
        commit = (
            subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5
            ).stdout.strip()
            or None
        )
    except (OSError, subprocess.SubprocessError):
        commit = None
    return {"measured_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"), "commit": commit}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", default="http://localhost:8080")
    p.add_argument("--route", default="/incidents")
    p.add_argument("--concurrency", type=int, default=10)
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--role", default="sre_oncall")
    p.add_argument("--out", default=str(ROOT / "docs" / "evidence" / "raw"))
    args = p.parse_args()
    result = {**run(args.base, args.route, args.concurrency, args.seconds, args.role), **stamp()}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"latency-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["percentiles_ms"]), f"failed={result['failed']}", f"-> {path}")


if __name__ == "__main__":
    main()
