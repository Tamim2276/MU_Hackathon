"""A–H API walkthrough: each scenario run through the HTTP API the way the demo does it, every call recorded.

For every scenario with a corrected reading (taken from GET /scenarios, nothing hard-coded) it:
  POST /runs → replay ticks (the worker's loops, run in-process) → GET /incidents → GET /incidents/{id}
  → POST /incidents/{id}/plans {} → approve → execute → verify → POST /incidents/{id}/closure
and stops where the platform stops (no incident, review needed, refused / escalated).

Writes docs/evidence/raw/walkthrough-A-H.json (every call: method, path, status, key fields) and prints a table.
In-memory stores; the analysis loops run in this process instead of the worker.

Run from backend/:
    ./.venv/Scripts/python ../tools/team/walkthrough.py          (Windows)
    .venv/bin/python ../tools/team/walkthrough.py                (Linux / macOS)
    add scenario letters (e.g. `A H`) to run only those
"""

# ruff: noqa: E501
from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
RAW = REPO / "docs" / "evidence" / "raw"
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient  # noqa: E402

from chabagan.adapters.config.settings import Settings  # noqa: E402
from chabagan.entrypoints.api.app import create_app  # noqa: E402
from chabagan.entrypoints.wiring import build  # noqa: E402
from chabagan.entrypoints.wiring.analysis import container_dep  # noqa: E402
from chabagan.entrypoints.worker.loops.attribution import assess_new, attribute_new  # noqa: E402
from chabagan.entrypoints.worker.loops.detector import detect_all  # noqa: E402
from chabagan.entrypoints.worker.loops.tail import extend_tails  # noqa: E402

SRE = {"X-Actor": "demo-sre", "X-Role": "sre_oncall"}
REPLAY_TICKS = 10
VERIFY_TICKS = 15


def _client(c: Any) -> TestClient:
    app = create_app(container=c)
    app.dependency_overrides[container_dep] = lambda: c  # analysis routes use the same in-memory stores
    return TestClient(app)


FIXTURES = REPO / "fixtures"  # tools/fixtures_kit/seed_proof.py points this at a regenerated set


def _container() -> Any:
    return build(
        Settings(_env_file=None, database_url="memory://", config_dir=str(REPO / "config"), fixtures_dir=str(FIXTURES))
    )


class Recorder:
    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.calls: list[dict[str, Any]] = []

    def __call__(self, method: str, path: str, keep: tuple[str, ...] = (), **kw: Any) -> tuple[int, Any]:
        r = self.client.request(method, path, **kw)
        body = r.json() if r.content else None
        short = {k: body.get(k) for k in keep if isinstance(body, dict) and k in body}
        if isinstance(body, dict) and r.status_code >= 400:
            short |= {k: body.get(k) for k in ("error", "message") if k in body}
        self.calls.append({"call": f"{method} {path}", "http": r.status_code, **short})
        return r.status_code, body


def _worker_pass(c: Any, run_id: str, ticks: int) -> None:
    """What the worker's loops do between API calls: replay a tick, detect, attribute, assess."""
    for _ in range(ticks):
        c.get("replay").tick(run_id)
        extend_tails(c)
        detect_all(c)
    attribute_new(c)
    assess_new(c)


def walk(scenario: str, reading: str) -> dict[str, Any]:
    c = _container()
    api = Recorder(_client(c))
    row: dict[str, Any] = {"scenario": scenario, "reading": reading}

    status, run = api("POST", "/runs", ("id", "status"), json={"scenario": scenario, "reading": reading}, headers=SRE)
    run_id = run["id"]
    detect_all(c)
    _worker_pass(c, run_id, REPLAY_TICKS)

    _, incidents = api("GET", f"/incidents?run_id={run_id}")
    if not incidents:
        row |= {"incident": None, "outcome": "no incident opened"}
        return row | {"calls": api.calls}
    inc = incidents[0]["id"]
    _, d = api("GET", f"/incidents/{inc}", ("status", "severity", "service"))
    att = c.get("attributions").latest(inc) or {}
    row |= {
        "incident": inc,
        "service": d.get("service"),
        "severity": d.get("severity"),
        "decision": att.get("decision"),
        "cause": f"{att.get('object_kind')}/{att.get('object_name')}" if att.get("object_name") else None,
        "plan_mechanism": (att.get("plan_request") or {}).get("mechanism"),
    }

    status, plan = api("POST", f"/incidents/{inc}/plans", ("status",), json={}, headers=SRE)
    if status != 201:
        _, d = api("GET", f"/incidents/{inc}", ("status",))
        row |= {"plan": status, "final_status": d["status"], "outcome": (plan or {}).get("message") or f"plan {status}"}
        return row | {"calls": api.calls}
    row["plan"] = plan["status"]
    if plan["status"] != "awaiting_approval":
        _, d = api("GET", f"/incidents/{inc}", ("status", "escalation_reasons"))
        refusals = [v["guard"] for a in plan["actions"] for v in a.get("verdicts", []) if v.get("outcome") == "refuse"]
        row |= {"final_status": d["status"], "outcome": f"plan {plan['status']}" + (f" by {', '.join(refusals)}" if refusals else "")}
        api("GET", f"/incidents/{inc}/evidence-bundle")
        return row | {"calls": api.calls}

    # The simulated world recovers only when a faulty field is changed back, so the walkthrough runs the plan's
    # field revert when it has one; the plan's first (least invasive) action is recorded next to it.
    first = plan["actions"][0]
    act = next((a for a in plan["actions"] if a["type"] == "set_field"), first)
    row["first_action"] = f"{first['type']} {first.get('target', '')}".strip()
    row["action"] = f"{act['type']} {act.get('target', '')}".strip()
    api("POST", f"/incidents/{inc}/approvals", ("status",), headers=SRE,
        json={"plan_id": plan["id"], "action_id": act["id"], "decision": "approved", "args_hash": act["args_hash"]})
    api("POST", f"/incidents/{inc}/actions", ("status",), json={"action_id": act["id"]},
        headers={**SRE, "Idempotency-Key": f"walk-{scenario}-{reading}"})
    c.get("dispatcher").run_once(worker_id="walkthrough", topics=None)
    early, _ = api("POST", f"/incidents/{inc}/closure", (), json={"note": "before verification"}, headers=SRE)

    closed = None
    for tick in range(1, VERIFY_TICKS + 1):
        c.get("replay").tick(run_id)
        extend_tails(c)
        detect_all(c)
        c.get("verifier").run_once()
        _, d = api("GET", f"/incidents/{inc}", ("status", "recovery_verified")) if tick == VERIFY_TICKS else (200, c.get("incident_service").get(inc))
        if d.get("recovery_verified"):
            status, closed = api("POST", f"/incidents/{inc}/closure", ("status",), json={"note": "recovered"}, headers=SRE)
            row["verified_after_ticks"] = tick
            break
        if d.get("status") in ("ESCALATED", "PLANNING"):
            break
    if closed:
        budget = closed.get("budget") or {}
        row |= {"final_status": closed["status"], "early_close": early, "budget_consumed_pct": budget.get("consumed"),
                "outcome": "fixed, verified, closed"}
    else:
        _, d = api("GET", f"/incidents/{inc}", ("status", "recovery_verified", "escalation_reasons"))
        row |= {"final_status": d["status"], "early_close": early, "outcome": "not verified"}
    api("GET", f"/history/{inc}")
    return row | {"calls": api.calls}


def main(only: set[str]) -> None:
    probe = _client(_container())
    entries = [e for e in probe.get("/scenarios").json() if e["reading"] == "corrected"]
    runs = [(e["scenario"], e["reading"]) for e in entries if not only or e["scenario"] in only]
    rows = [walk(s, r) for s, r in sorted(set(runs))]

    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    out = {"commit": commit, "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "store": "memory://",
           "note": "analysis loops run in-process between API calls; every other step is an HTTP call", "rows": rows}
    name = "walkthrough-A-H.json" if not only else f"walkthrough-{''.join(sorted(only))}.json"
    (RAW / name).write_text(json.dumps(out, indent=2, default=str) + "\n", encoding="utf-8")

    cols = ("scenario", "severity", "decision", "cause", "plan", "final_status", "budget_consumed_pct", "outcome")
    print(" | ".join(cols))
    for r in rows:
        print(" | ".join(str(r.get(k, "")) for k in cols))
    print(f"wrote docs/evidence/raw/{name} ({commit})")


if __name__ == "__main__":
    main({a.upper() for a in sys.argv[1:]})
