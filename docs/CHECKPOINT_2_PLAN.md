# Checkpoint 2 plan — CHA-BAGAN OPS AI

Dec 4, 2026 · Yeaser

## Where we stand

The analysis half works end to end with a UI; the decision half (plan → approve → execute → verify → close) has backend pieces but no UI yet, and that is the CP2 critical path. We have about 2 h 50 min of coding: 20:50–21:00 and 21:30–23:50. Checkpoint 2 is at 00:30 BST and the judges focus on working core features and UX.

| Person | Done (on main) | In progress | Points |
| --- | --- | --- | --- |
| Yeaser | Y1–Y6: replay, SLO engine, detector, attribution, impact + severity, ET-20…ET-34 evidence | — | 20 / 33 |
| Ragib | R1–R3: lifecycle, persistence, safety chain, plans, approvals | R4 executor on `feat/r4-executor` (6 commits, not merged); R5 on `feat/r5-verify` (not pushed) | 11 / 34 |
| Ariful | A1–A4: skeleton, UI shell, live dashboard, incident list + detail (overview, cause, impact) | — | 10 / 33 |

Team total: 41 / 100. The build plan's CP2 target is about 59%.

Time rules from the organisers: coding is frozen 21:00–21:30 (dinner). Deployment is not graded. UI carries marks, but UX matters more: how easily a user moves through the flow.

## Schedule

Ragib's R4 merge before dinner unblocks everyone else; everything must be on `main` by 23:50.

| Time (BST) | Ragib | Ariful | Yeaser |
| --- | --- | --- | --- |
| 20:50–21:00 | Open the PR for `feat/r4-executor` and merge it | Pull `main`; agree the plan/approve/execute/verify endpoints with Ragib | Post the B paging message to the team |
| 21:00–21:30 | Dinner, coding frozen | Dinner, coding frozen | Dinner, coding frozen |
| 21:30–22:30 | R5: verifier, close with budget, escalate, evidence bundle | A5: Plan tab with safety chain, Approve, Execute, Send again | Config fix for B (20 min), then the A recovery check on `main` |
| 22:30–23:20 | R6 minimal: Qwen2.5 + rules, model name shown | A5: Verify & close panel, READ-ONLY banner, History tab | Walk C–H through the UI as a judge; send bugs to owners |
| 23:20–23:50 | Check F, G, H; push and merge | Polish UX states; push and merge | Rehearse own demo part; set up the spare laptop |
| 23:50–00:25 | Integration window (all three): pull `main`, tests, two timed run-throughs | Demo machine (Ariful's laptop) | Hot spare (Yeaser's laptop) |
| 00:25 | Stop changing code | Browser tabs open on the demo pages | — |

## What CP2 must show

Of 12 items the build plan lists for CP2 (section 10.3), 2 are ready, 8 are built in the backend but not merged, not tested together or without UI, and 2 are not started.

| What the judges see | Owner | Status now |
| --- | --- | --- |
| A: cause with evidence (object, fields, commit `a41f9c2`, metric, log, span, ruled-out list) | Yeaser + Ariful | Ready on `main` |
| C, D, E analysis (shed rate, amplification, one bad pod) | Yeaser + Ariful | Ready on `main` |
| AI narrative with the model named | Ragib (R6) | Missing: narrative comes from rules only |
| Plan with the safety chain holding it (human change 10 min ago) | Ragib (R3) + Ariful (A5) | Backend on `main`, no UI |
| Named approval → execute → send again → one effect, two records | Ragib (R4) + Ariful (A5) | Backend on `feat/r4-executor`, not merged; no UI |
| Telemetry recovers after the fix | Yeaser (tail) + Ragib (world writes) | Not tested together |
| Verified → closed with budget used | Ragib (R5) + Ariful (A5) | R5 in progress, not pushed; no UI |
| F held (human + `EMERGENCY-1142`, author and age shown) | Ragib | Guards on `main`; check on replay |
| G refused → escalated with both controllers as evidence | Ragib (R4 + R5) | Controller sim on R4 branch; escalation needs R5 |
| H: rollback to `0` refused by `value_sanity` → escalated | Ragib + Yeaser | Attribution flags `0` as invalid; refusal and escalation need R5 |
| READ-ONLY mode via the fault flag | Ragib (R4) + Ariful (banner) | Backend on R4 branch; banner missing |
| Two API instances + nginx, kill `api1` | Ariful (A7) | Not started: `docker-compose.yml` has only `postgres` |

## Ragib: close the decision chain

Ragib carries the most CP2 weight: R4 merged now, R5 by 22:30, a minimal AI step by 23:20.

- [ ] **Before 21:00:** PR `feat/r4-executor` → `main` and merge it. Done when `main` has the executor, outbox, dispatcher, simulated cluster, controller sim, fail-closed mode and `make demo-replay`.
- [ ] **Before 21:00:** send Ariful the endpoints and response shapes for plan, approve, execute, send again, verify and close. He builds the UI against them.
- [ ] **21:30–22:30, R5:** verifier loop (cause removed vs symptom resolved, hold ticks), close with budget consumed, escalate/resume, `GET /incidents/{id}/evidence-bundle`. Push `feat/r5-verify` with the `incident_command` alias.
- [ ] **22:30–23:20, R6 minimal:** Qwen2.5 via Ollama, with rules as the fallback in `GuardedReasoning`; show which model answered on the narrative. Gemini Live gets a 30-minute spike only if Qwen works by 23:00; otherwise say "Gemini lands at CP3".
- [ ] **23:20–23:40:** replay F, G and H through the API and check them against the run sheet below.

If R5 slips past 22:45, cut R6 to the rules path with the model shown as "rules" and say so in the demo.

## Ariful: the action UI (A5) first

A5 is where the judges will click, so it comes before A7; the two-instance setup moves to CP3 unless A5 is done by 23:00.

- [ ] **21:30–22:30, Plan tab:** actions in ladder order, safety chain table (guard, pass/hold/refuse, reason), Approve / Reject / Escalate.
- [ ] **21:30–22:30, Actions panel:** Execute shows the idempotency key; Send again reuses it and shows "replay recorded, no second effect".
- [ ] **22:30–23:20, Verify & close:** cause removed, symptom resolved, hold progress; Close disabled until verified; budget consumed on closure.
- [ ] **22:30–23:20, READ-ONLY:** a 503 `READ_ONLY_MODE` shows a toast and a red banner.
- [ ] **22:30–23:20, History tab:** event timeline with BST time, actor and note.
- [ ] **23:20–23:50, UX pass:** the whole path from the incident list to Close works without typing an id; loading, empty and error states are clear; disabled buttons say why (role, not verified).
- [ ] **Only if A5 is done by 23:00, A7 minimal:** `api` + `worker` in compose. Otherwise say at the demo: "two instances behind nginx land at CP3".

Use mock mode, labelled as mock, until Ragib's R5 lands; switch to the real API before 23:50.

## Yeaser: make the chain hold together

Yeaser's CP2 tasks (Y5, Y6) are done, so his job until 00:30 is integration: the recovery after the fix, and checking every scenario the way a judge will see it.

- [ ] **Before 21:00:** post the B paging message (B Part I pages through tier 2 at about 7×, while the organiser case expects no page).
- [ ] **21:30–21:50, if nobody objects:** set tiers 2–4 in `config/slo.yaml` to `ticket`; rerun the ET-22, ET-23 and ET-34 evidence and update those entries.
- [ ] **21:50–22:40, A recovery check:** with R4 on `main`, replay A, run the rollback through Ragib's executor, and confirm the world write reaches the tail generator so the user-visible SLI goes back under the objective. Add a test for it. If the world wiring differs, send Ragib the exact names.
- [ ] **22:40–23:20, judge walk-through:** replay C, D, E, F, G and H in the UI; list bugs per owner; fix only his own files.
- [ ] **23:20–23:50:** rehearse his demo part (A cause, then B, D, E in under a minute); run the same stack on his laptop as the spare.

Y7 (72-hour SLOs) waits until after CP2.

## Simulation run sheet

Replay these eight scenarios, corrected reading, and tick each one only when what you see matches the right-hand column. A–E and H show the numbers from today's evidence runs (`docs/evidence/raw/`); F, G and H's refusal and escalation show what the build plan expects, not yet run.

| Scenario | Run by | Check that you see |
| --- | --- | --- |
| A, pool cut | Yeaser, then Ragib | SEV-1 "tier 1 fired: 1h 137x and 5m 137x >= 14.4x"; cause `DestinationRule/ledger-service`, maxConnections 200→20 and http1MaxPendingRequests 1024→10, commit `a41f9c2`; 4,260 errors in 30,000 (14.2%); rollback held by the recent-human-change guard; approve → execute → send again = one effect; recovers; closed with 1.64% of the budget used |
| B, canary | Yeaser | SEV-2, no page; 18 user-visible errors in 25,758; 4,242 canary rows excluded |
| C, limiter | Yeaser | limiter 150→70 (CFG-018); 9,000 shed rows excluded (30%); 105 user-visible errors in 21,000 |
| D, retries | Yeaser | retries 0→2 (CFG-019); budget charged 1,200 user errors, not 3,600 attempts; Part I 12% vs 4% = 3×; corrected 11.1% failed attempts, 3 attempts per failed request, 1.08× load |
| E, one pod | Yeaser | no config cause; pod `payments-api-7d9f8c6b5-x4k2p` named; radius one pod; SEV-2 |
| F, emergency change | Ragib | rollback held: human change with `EMERGENCY-1142`, author and age shown |
| G, GitOps self-heal | Ragib | fix refused (the controller would undo it in 30 s) → escalated with both controllers as evidence |
| H, bad rollback | Ragib + Yeaser | NEEDS_REVIEW; CFG-022 0→20 flagged "previous value maxConnections=0 is below the minimum 1"; rollback to `0` refused by `value_sanity` → escalated |

Known difference: B and C under the Part I reading page as SEV-1 because every ladder tier pages today. The config fix in Yeaser's plan changes that; without it, say so if asked.

## Demo script (about 3 min 30 s)

This follows build plan section 10.3, with the numbers from our own runs; the kill-`api1` step is used only if A7 lands.

| Time | Who | Click | Say |
| --- | --- | --- | --- |
| 0:00 | Yeaser | A → Cause tab | "payments-api is the victim. The cause is `DestinationRule/ledger-service`: maxConnections 200→20 and the pending limit 1024→10, commit a41f9c2. Here are the metric, log and span, and what we ruled out." |
| 0:45 | Ragib | Plan tab, safety chain | "We propose the rollback, but the first guard holds it: a person made this change 10 minutes ago. It might be deliberate." |
| 1:15 | Ragib | Approve → Execute → Send again | "A named human approves the exact action. Sent twice: one effect, two records." |
| 1:45 | Ragib | Verify → Close | "We close only after users recovered for the hold period: 1.64% of the month's budget was used." |
| 2:15 | Ragib | Replay G | "A GitOps controller would undo our fix in 30 seconds and flap. We refuse and escalate, with both controllers as evidence." |
| 2:45 | Yeaser | B, D, E impact tabs | "Canary: SEV-2, no page. Retries: 12% fail inside, 4% reach users. One bad pod: SEV-2 with the pod named." |
| 3:15 | Ariful | Set `FAULT_AUDIT_STORE_DOWN=1` (and kill `api1` if A7 landed) | "If our audit trail is unreachable, we refuse to act and show READ-ONLY." |

If a step is not ready: show it in the API at `/docs` or the test output, and say plainly what is missing and when it lands. Never show mock data as if it were real.

## Integration window and cut list

From 23:50 nobody adds features: merge, test, rehearse twice, and stop changing code at 00:25.

- [ ] 23:50: every branch merged to `main`, tests green
- [ ] Ariful's laptop (demo machine): pull `main`, install, start the stack
- [ ] Fast test suite green on `main`
- [ ] Run-through 1 with a timer (target under 3 min 30 s)
- [ ] Fixes only in each owner's own files; anything else goes to its owner
- [ ] Run-through 2
- [ ] Yeaser's laptop running the same stack as the spare
- [ ] 00:25: code frozen; tabs open on the incident list, A Cause, A Plan, G, B Impact and `/docs`

If we are behind at 23:00, cut in this order, and say at the demo what moved to CP3:

1. A7 two instances + kill `api1`
2. Gemini Live (keep Qwen2.5 + rules, model shown)
3. A5 History tab (show history through the API instead)
4. B Part I config fix (explain the FAQ vs acceptance-case conflict instead)

Never cut: A end to end, the plan with its safety chain, approve → execute → send again, verify → close.
