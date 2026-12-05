# Progress — Ariful (track total: 33 points)

| Task | Points | Status (todo / doing / done) | Commit | Note |
|---|---|---|---|---|
| A1 | 2 | done | main (3 PRs) | skeleton, configs, Makefile, organiser material, frontend skeleton, CI |
| A2 | 1 | done | 188a93a, 5c77bd6, S3 | shell, role switcher, banners, API client + mock mode, BST/number formatting, error toast |
| A3 | 3 | done | 3193771, dc8988b, dbfa753, P4 | /dashboard/summary router, live dashboard (14B-1), scenario runner, SLO config editor with recompute |
| A4 | 4 | done | 6ddf4e7, f9e84bf, 1102138, S5 | incident list + filters, detail header, overview (indicator, exclusions, burn ladder), cause with evidence + untrusted text + confirm/correct/decline, impact + severity change; uses Y5/Y6 endpoints |
| A5 | 4 | done | 717e67e, S3-S5 | plan + safety chain, approve/reject/escalate, execute + send again (idempotency key), verify & close (close gated on verification), READ-ONLY banner on 503, history timeline, evidence viewer; closure needs Ragib's POST /incidents/{id}/closure route |
| A6 | 3 | done | 9062bb3 | agent trajectory player, kill switch + autonomy table, guardrail and injection feeds, /learn page |
| A7 | 3 | skipped | — | Docker / nginx: skipped on purpose in the final moment plan |
| A8 | 4 | done | feat/a8-self-observability | prom/otel/noop self-telemetry + /metrics, request middleware + per-minute stats, own SLO, heartbeat loop + dead-man check in the API, 3 alerts fire/clear with evidence (/alerts), platform tiles, System page, measure_latency.py; needs Ragib's 3-line install hook in app.py for the middleware; ET-96, ET-97, ET-103, ET-104 |
| A9 | 4 | done | 026edfd | live Prometheus/Loki/Tempo adapters, circuit-breaker failover, /telemetry/status |
| A10 | 3 | done | 8591edd | README, Rules of Evidence entries, ADR, C4, judge Q&A, demo script |
| A11 | 2 | skipped | — | rolling release built (zip, ET-102 measured) but not merged: skipped on purpose in the final moment plan |
| Final T3 | — | done (not committed) | feat/simple-ui | final moment plan track 3: Home · Try it · Incidents · Agent + Advanced menu; Try it page (run a sample, new data by seed / upload with field errors, create-your-own form behind a flag) on contract C2/C3 with mocks; incident page as a story (step bar, "What should I do now?", plain summaries, expert tabs under Show details, slot for Ragib's AgentFlowGraph); Beginner / Expert switch, glossary tooltips, role asked only when needed, own name as X-Actor |

**Done:** 28 of the 28 points not skipped (A7 and A11 skipped on purpose); final-plan track 3 built
**Last updated:** 07:15 BST, Sat 5 Dec
