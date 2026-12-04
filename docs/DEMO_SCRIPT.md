# Final demo script — 3 minutes + 2 minutes Q&A

Rehearse with a timer. One person drives the laptop, the speaker points. Say the numbers out loud.
The API-level walkthrough of A–H is in [`DEMO_WALKTHROUGH.md`](DEMO_WALKTHROUGH.md); answers to likely
questions are in [`JUDGE_QA.md`](JUDGE_QA.md).

## Before the judges arrive (10 minutes)

On the demo laptop (Windows), from the repo root, on the frozen commit:

```powershell
git log -1 --oneline                                                  # the frozen commit
powershell -ExecutionPolicy Bypass -File tools\team\run_windows.ps1   # PostgreSQL + API + worker + UI
```

Then in the browser at http://localhost:3000:

1. Check the top bar says `instance … · v…` (the UI reaches the API) and the System page shows the worker alive.
2. **Scenarios** → reading *corrected*, speed **10×** → replay **B**, then **A**. (At higher speeds the
   30-minute human-change hold passes before you reach the Plan tab.)
3. Open tabs: Dashboard · A's incident (Cause tab) · A's incident (Plan & actions) · System · `/docs` on :8000.
4. Optional, only if the observability stack is part of the demo: `docker compose -f stack/docker-compose.yml up -d`
   with `telemetry.mode: failover`.

## The three minutes (BUILD_PLAN 13.3)

| Time | Speaker | Click | Say |
|---|---|---|---|
| 0:00–0:20 | Ariful | Dashboard | "An AI on-call engineer for a payments mesh. Three questions: is the SLO really burning, what exactly broke, is it safe to fix alone?" |
| 0:20–1:00 | Yeaser | B tile → A incident → Cause tab | "B: the raw error rate is 14.2%, but 4,242 of those were the canary — users saw 18 failures in 25,758, 0.07%: no page. A: the cause is `DestinationRule/ledger-service`, maxConnections 200→20 and the pending limit 1024→10, commit a41f9c2 — here are the metric, log and span, and what we ruled out." |
| 1:00–1:50 | Ragib | Plan & actions → safety chain → Approve → Execute → Send again | "We propose the rollback; the first guard holds it — a person changed this 10 minutes ago. A named human approves the exact action. Sent twice: one effect, two records." |
| 1:50–2:30 | Ariful | System page; stop the worker window → alert fires; (stack demo: `docker compose -f stack/docker-compose.yml stop prometheus` → backup banner) | "We watch ourselves: our own SLO, a dead-man's switch on the worker, three alerts that fire and clear with evidence. If our audit store is down we refuse to act and show READ-ONLY." |
| 2:30–3:00 | Yeaser | Verify & close → Close | "We close only after users recovered for the hold period, and we record the budget used." |

READ-ONLY step (if shown): close the API window, start it again with
`powershell -ExecutionPolicy Bypass -File tools\team\run_windows.ps1 -ReadOnly`, press Execute → red banner and
toast. Restart normally afterwards.

## If something fails live

| What fails | Do this, and say so |
|---|---|
| The UI cannot reach the API | Show the same step in Swagger (`http://localhost:8000/docs`) — "this is the API view" |
| Verification does not complete in time | Show the History tab: the action applied, the verifier's readings; say what is missing |
| A step is planned, not built | Say "planned" — never show mock data as real (the purple MOCK DATA banner marks mock mode) |
| The laptop fails | Yeaser's laptop is the hot spare with the same commit |

Rule: if something fails, say what the platform did about it — that is part of the product.
