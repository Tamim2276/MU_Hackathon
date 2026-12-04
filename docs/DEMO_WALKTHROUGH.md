# A–H API walkthrough (CP2)

Each scenario is driven through the HTTP API the way the demo does it. Every call and its status code is
recorded in `docs/evidence/raw/walkthrough-A-H.json`.

```powershell
cd backend
.venv\Scripts\python ..\tools\team\walkthrough.py        # all scenarios
.venv\Scripts\python ..\tools\team\walkthrough.py A H    # only these
```

The script uses in-memory stores and runs the worker's loops (replay tick, detect, attribute, assess,
dispatch, verify) in-process between API calls. Everything else is an HTTP call. The scenario list comes
from `GET /scenarios`; nothing in the script names a scenario's objects.

## The calls, in order

| Step | Call | Role | What to look at |
|---|---|---|---|
| 1 | `POST /runs` `{"scenario": "A", "reading": "corrected"}` | sre_oncall | `201`, run id, `replaying` |
| 2 | `GET /incidents?run_id=…` | any | the incident the detector opened |
| 3 | `GET /incidents/{id}` | any | status `ATTRIBUTED`, severity, service |
| 4 | `POST /incidents/{id}/plans` `{}` | sre_oncall | mechanism and target come from the attribution's `plan_request`; `awaiting_approval` or `refused` |
| 5 | `POST /incidents/{id}/approvals` `{plan_id, action_id, decision, args_hash}` | sre_oncall | `200 approved`; `action_id` picks which action (default: the first) |
| 6 | `POST /incidents/{id}/actions` `{action_id}` + `Idempotency-Key` | sre_oncall | `202 queued`; the dispatcher applies it |
| 7 | `POST /incidents/{id}/closure` (too early) | sre_oncall | `409 VERIFICATION_MISSING` |
| 8 | (worker verifies: 3 healthy readings in a row) | — | `recovery_verified: true`, status stays `VERIFYING` |
| 9 | `POST /incidents/{id}/closure` `{"note": …}` | sre_oncall | `200 RESOLVED`, `budget.consumed` / `budget.remaining` |
| 10 | `GET /history/{id}` | any | every transition, with actor and note |
| — | refused plan: `GET /incidents/{id}/evidence-bundle` | any | incident, cause, impact, plans, history for the human taking over |

## Result (corrected readings)

Commit `dca1e75` plus the uncommitted D revert-path fix below. Run at 2026-12-04T17:24:26Z.

| Scenario | Severity | Cause | Plan | Action run | Verified after | End | Budget consumed |
|---|---|---|---|---|---|---|---|
| A | SEV-1 | DestinationRule/ledger-service | awaiting_approval | set_field (revert) | 12 ticks | RESOLVED | 1.6547 % |
| B | SEV-2 | DestinationRule/ledger-service-canary | awaiting_approval | quarantine_subset canary | 2 ticks | RESOLVED | 0.0077 % |
| C | SEV-1 | EnvoyFilter/gateway-local-ratelimit | awaiting_approval | set_field (revert) | 12 ticks | RESOLVED | 0.0517 % |
| D | SEV-1 | VirtualService/payments-to-ledger | awaiting_approval | set_field (revert attempts)¹ | 12 ticks | RESOLVED | 0.4742 % |
| E | SEV-2 | Pod/payments-api-7d9f8c6b5-x4k2p | awaiting_approval | quarantine_pod | 2 ticks | RESOLVED | 0.0062 % |
| F | SEV-1 | DestinationRule/ledger-service | awaiting_approval² | set_field (revert) | 12 ticks | RESOLVED | 1.6547 % |
| G | SEV-1 | DestinationRule/ledger-service | refused (self_heal_owner) | — | — | ESCALATED | — |
| H | SEV-1 | DestinationRule/ledger-service | refused (value_sanity) | — | — | ESCALATED | — |

In every executed case, closing before verification returned `409 VERIFICATION_MISSING`.

¹ D's plan lists `circuit_break_route` first (the ladder puts circuit-break before roll back) and the
revert second. The simulated world only recovers when a faulty field is changed back, so the
walkthrough approves and runs the revert by `action_id`. In the demo, approve the second action.

² F: the statement asks for the rollback to be proposed, not executed, with approval required. The plan
waits for approval; the walkthrough then approves it as a human would.

## Bug found by this walkthrough (fixed, uncommitted)

D could never verify. The attribution names the field as matched (`http[].retries.attempts`), and the
plan's revert wrote that name. The faulty value lives under `http[0].retries.attempts`, so the revert
added a new key and the burn stayed at about 40×. Now `plan_request.changes` carries the exact path from
the change event. Regression test: `test_d_revert_writes_the_exact_field_path_and_verifies`.

## Not covered here

- Postgres with separate API and worker processes: this run uses one process and in-memory stores.
- Part I readings: run `POST /runs` with `"reading": "part1"`; the script only walks the corrected ones.
- Two API instances behind nginx: CP4.
