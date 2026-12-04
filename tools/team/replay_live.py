#!/usr/bin/env python3
"""Send an advanced scenario's OTLP traces and logs through the Collector, tagged with a run id (A9, R7).

Like the organiser's tools/replay_otlp.py, plus the resource attribute `run.id` on every span and log,
so the live Loki / Tempo adapters can find the data of one platform run. Standard library only.

  python tools/team/replay_live.py I --run-id RUN-0007                 # to http://localhost:4318
  python tools/team/replay_live.py I --run-id RUN-0007 --shift-to-now  # timestamps moved to "now"
  python tools/team/replay_live.py --variant http2 --run-id RUN-0008
"""

from __future__ import annotations

import argparse
import copy
import json
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "advanced"


def tag(payload: dict[str, Any], key: str, run_id: str) -> dict[str, Any]:
    """Add resource attribute run.id to every resourceSpans / resourceLogs entry (a copy; input untouched)."""
    out = copy.deepcopy(payload)
    for resource_entry in out.get(key, []):
        attrs = resource_entry.setdefault("resource", {}).setdefault("attributes", [])
        attrs[:] = [a for a in attrs if a.get("key") != "run.id"]
        attrs.append({"key": "run.id", "value": {"stringValue": run_id}})
    return out


def shift(obj: Any, delta_ns: int) -> Any:
    if isinstance(obj, dict):
        return {
            k: (
                str(int(v) + delta_ns)
                if k.endswith("UnixNano") and isinstance(v, str)
                else shift(v, delta_ns)
            )
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [shift(x, delta_ns) for x in obj]
    return obj


def post(url: str, body: dict[str, Any]) -> int:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return int(r.status)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario", nargs="?", help="I..Q")
    ap.add_argument("--variant")
    ap.add_argument("--run-id", required=True, help="the platform run these signals belong to (RUN-…)")
    ap.add_argument("--endpoint", default="http://localhost:4318")
    ap.add_argument("--shift-to-now", action="store_true")
    a = ap.parse_args()
    if not (a.scenario or a.variant):
        ap.error("give a scenario (I..Q) or --variant NAME")
    path = (
        FIXTURES / "variants" / f"{a.variant}.json" if a.variant else FIXTURES / f"scenario-{a.scenario}.json"
    )
    doc = json.loads(path.read_text(encoding="utf-8"))
    traces = tag(doc["otlp"]["traces"], "resourceSpans", a.run_id)
    logs = tag(doc["otlp"]["logs"], "resourceLogs", a.run_id)
    if a.shift_to_now:
        delta = time.time_ns() - int(datetime.fromisoformat(doc["window"]["end"]).timestamp() * 1e9)
        traces, logs = shift(traces, delta), shift(logs, delta)
    if traces.get("resourceSpans"):
        print("traces:", post(a.endpoint + "/v1/traces", traces))
    if logs.get("resourceLogs"):
        print("logs:", post(a.endpoint + "/v1/logs", logs))


if __name__ == "__main__":
    main()
