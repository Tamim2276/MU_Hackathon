#!/usr/bin/env python3
"""Serve an advanced scenario's counters as Prometheus metrics at a moving "now" (A9, R7).

The Collector's `prometheus` receiver scrapes this on :9464, so metrics reach Prometheus through the
Collector like traces and logs do. Each scrape shows the point for the current replay position; one
fixture minute passes every `--seconds-per-point` real seconds. Scrape-gap points (null) are left out,
so a gap stays a gap. Every series carries `run_id`. Standard library only.

  python tools/team/fixture_exporter.py I --run-id RUN-0007
  python tools/team/fixture_exporter.py I --run-id RUN-0007 --from-end 120 --seconds-per-point 5
"""

from __future__ import annotations

import argparse
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "advanced"


def esc(v: str) -> str:
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def position(started: float, now: float, first: int, last: int, seconds_per_point: float) -> int:
    """Index of the point to expose: advances one point per `seconds_per_point`, then holds at `last`."""
    return min(last, first + int((now - started) // seconds_per_point))


def render(counters: list[dict[str, Any]], index: int, run_id: str) -> str:
    lines: list[str] = []
    typed: set[str] = set()
    for s in sorted(counters, key=lambda c: (c["name"], json.dumps(c["labels"], sort_keys=True))):
        name = s["name"]
        if name not in typed:
            kind = (
                "gauge" if s.get("type") == "gauge" else ("counter" if name.endswith("_total") else "untyped")
            )
            lines.append(f"# TYPE {name} {kind}")
            typed.add(name)
        value = s["values"][index] if index < len(s["values"]) else None
        if value is None:
            continue  # scrape gap: keep it a gap
        labels = {**s["labels"], "run_id": run_id}
        body = ",".join(f'{k}="{esc(v)}"' for k, v in sorted(labels.items()))
        lines.append(f"{name}{{{body}}} {value}")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario", nargs="?", help="I..Q")
    ap.add_argument("--variant")
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--port", type=int, default=9464)
    ap.add_argument("--from-end", type=int, default=60, help="start this many points before the window end")
    ap.add_argument("--seconds-per-point", type=float, default=15.0)
    a = ap.parse_args()
    if not (a.scenario or a.variant):
        ap.error("give a scenario (I..Q) or --variant NAME")
    path = (
        FIXTURES / "variants" / f"{a.variant}.json" if a.variant else FIXTURES / f"scenario-{a.scenario}.json"
    )
    counters = json.loads(path.read_text(encoding="utf-8"))["counters"]
    last = max(len(s["values"]) for s in counters) - 1
    first = max(0, last - a.from_end)
    started = time.monotonic()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (http.server API)
            if self.path.split("?")[0] != "/metrics":
                self.send_error(404)
                return
            idx = position(started, time.monotonic(), first, last, a.seconds_per_point)
            body = render(counters, idx, a.run_id).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    print(
        f"fixture exporter: {len(counters)} series, points {first}..{last}, http://0.0.0.0:{a.port}/metrics"
    )
    ThreadingHTTPServer(("0.0.0.0", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
