# Rules of Evidence — CHA-BAGAN OPS AI

One entry per claim. Each entry is written by the owner of the feature
and checked by Ariful (A10) against BUILD_PLAN section 3.1.
Judges should be able to rerun any entry from what is written here.

## Run header (filled once, at freeze)

| Field | Value |
|---|---|
| Frozen commit | `TODO: git rev-parse HEAD at freeze` |
| Fixture seed | `TODO` |
| Environment | `TODO: OS, CPU, RAM, Docker version, docker compose version` |
| Dependencies | `backend/pyproject.toml` (Python 3.12), `frontend/package-lock.json` (Node 22) |
| Stack started with | `TODO: e.g. make up` |
| Time zone of timestamps | Timestamps in raw files are UTC; the UI shows BST (UTC+6) |

## Labels

Every entry carries exactly one label. Use the weakest label that is true.

| Label | Meaning | Minimum proof |
|---|---|---|
| **implemented** | Code exists and an automated test passes. Nothing was measured on a running stack. | Test id + test file path |
| **simulated** | Shown by replaying fixtures or injecting a fault, not on live telemetry. | Test or script + raw output file |
| **measured** | Numbers recorded from the running stack (containers up, requests through nginx). | Raw file in `docs/evidence/raw/` with timestamp |
| **proposed** | Designed or partly built, not working end to end. Say what is missing. | Link to ADR or design note |

## Entry format

Copy this block for every claim. Keep the field names exactly as they are,
so the completeness check can parse them.

```markdown
### ET-XX — <one-line claim>

- **Requirement:** <BUILD_PLAN 3.1 row, e.g. R2 attribution / 14C-1>
- **Label:** implemented | simulated | measured | proposed
- **Owner:** <name>
- **Environment:** <local / compose stack; DB; AI path used (Gemini / Qwen / rules)>
- **Workload:** <scenario + reading (Part I / corrected), replay speed, request count>
- **Steps:**
  1. <exact command or UI action>
  2. ...
- **Expected:** <what should happen, with numbers where the statement gives them>
- **Observed:** <what actually happened, with numbers; copy, do not round>
- **Logs / metrics:** <paths in docs/evidence/raw/, test output, query used>
- **Limitations:** <what this does not prove; known gaps>
- **Commit:** <short hash the result was taken on>
- **Seed:** <fixture seed>
- **Timestamp:** <UTC, ISO 8601>
```

Rules for writing entries:

- **Observed** is what happened, not what was expected. If they differ,
  say so and keep the entry; do not delete a failing result.
- Raw outputs go in `docs/evidence/raw/<ET-id>-<short-name>.json` (or `.txt`).
- Log lines and commit messages quoted here are untrusted data. Put them in
  code blocks, never as plain prose.
- Never write a scenario result from memory. Paste it from the test or script output.

## Index

Status: `todo` → `draft` (owner wrote it) → `checked` (Ariful verified the raw file exists and the label fits).

### R2 attribution / R3 impact and severity — owner Yeaser (Y5, Y6)

| ID | Claim (from BUILD_PLAN appendix) | Label | Status |
|---|---|---|---|
| ET-20 | A (Part I): change on the destination rule, field + old → new + commit identified; evidence has ≥ 1 metric, log and span | simulated | draft |
| ET-21 | A (corrected): both fields of the same commit; older revision ruled out | simulated | draft |
| ET-22 | B: spike attributed to the canary route, not to the edge service; SEV-2; no page | simulated | draft |
| ET-23 | C: limiter change; shed requests are not application failures; shed rate reported | simulated | draft |
| ET-24 | D: retries change explained; budget charged on user failures; amplification both readings | simulated | draft |
| ET-25 | E: no config cause; the faulty pod named; edge service not blamed; radius = one replica | simulated | draft |
| ET-26 | H: failed rollback named; rolling back again refused, escalated | simulated | draft |
| ET-27 | A with spans, logs and revisions removed → UNATTRIBUTED / NEEDS_REVIEW listing each missing item | simulated | draft |
| ET-28 | Right timing, no mechanism signal → "correlated with", NEEDS_REVIEW, never "cause" | simulated | draft |
| ET-29 | Failing calls to one service + a change on a different object → that change is not the cause | implemented | draft |
| ET-30 | Rephrased logs: LLM path unchanged; rules path lowers support → NEEDS_REVIEW | simulated | draft |
| ET-31 | D amplification figures, Part I and corrected readings | simulated | draft |
| ET-32 | Errors on a service off the user path never make SEV-1 | implemented | draft |
| ET-33 | Services sharing a namespace or team are not added to the blast radius | implemented | draft |
| ET-34 | Severity reason names tier, windows and factor | simulated | draft |

### Other owners

Ragib (R1–R9) and Ariful (A3–A11) entries are added here in the same table
shape as their features land. Section 3.1 rows 14A–14D must all appear before freeze.

## Entries

<!-- Add entries below, in ET order. -->

### ET-20 — A (Part I): the destination-rule change is identified with field, old → new and commit; evidence has a metric, a log and a span

- **Requirement:** R2 attribution
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, `DATABASE_URL=memory://` (in-memory stores), AI path: rules (GuardedReasoning, no model)
- **Workload:** scenario A, Part I reading, fixture replay to the end (30000 request rows), detector → attribution loop → impact loop
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k "test_a_pool_cut or test_a_claim_has or test_a_is_attributed" tests/unit/attribution/test_ranking.py tests/unit/attribution/test_evidence.py tests/unit/attribution/test_attribute_cause.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py` (writes the raw file)
- **Expected:** `DestinationRule/ledger-service`, `trafficPolicy.connectionPool.tcp.maxConnections` 200 → 20, change event of commit `a41f9c2`; evidence with metric, log and trace.
- **Observed:** decision ATTRIBUTED, support supported, failure mode UO, object `DestinationRule/ledger-service`, field `trafficPolicy.connectionPool.tcp.maxConnections` 200 → 20, change ref CFG-014 (evidence label of CFG-014: commit `a41f9c2`), mechanism `pool_connections_lowered`, signal `envoy_cluster_upstream_cx_overflow` = seen. Supporting evidence: metric MET-A2, MET-A3, MET-A4; span SPN-A3; log LOG-A1, LOG-A2; change CFG-014. Ruled out: CFG-009 (100 → 200, "does not explain UO in this direction"), pod crash, timeout, genuine upstream error. Timing `after_onset_unsynced`, with the note that the recorded time 20:01 UTC is after the onset 20:00 UTC and only a commit time is known. Incident INC-0001 status ATTRIBUTED. Tests: 5/5 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-20-a-part1-attribution.json` (`observed.ranking`, `observed.pipeline.evidence`, each item with its query text)
- **Limitations:** fixture replay, not live telemetry. In the Part I fixture the commit time is after the onset and no sync time exists, so the claim is kept with that doubt written down.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-21 — A (corrected): both fields of the same commit are named; the older revision is ruled out

- **Requirement:** R2 attribution
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, `DATABASE_URL=memory://`, AI path: rules
- **Workload:** scenario A, corrected reading, fixture replay to the end (30000 request rows)
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k "test_a_pool_cut or test_corrected_a_pending or test_a_is_attributed" tests/unit/attribution/test_ranking.py tests/unit/attribution/test_evidence.py tests/unit/attribution/test_attribute_cause.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** one claim with both fields of the commit (maxConnections 200 → 20 and http1MaxPendingRequests 1024 → 10); the earlier 100 → 200 revision ruled out with a reason.
- **Observed:** decision ATTRIBUTED, support supported, failure mode UO, object `DestinationRule/ledger-service`; changes `trafficPolicy.connectionPool.tcp.maxConnections` 200 → 20 and `trafficPolicy.connectionPool.http.http1MaxPendingRequests` 1024 → 10, change refs CFG-014 and CFG-014b, mechanisms `pending_limit_lowered`, `pool_connections_lowered`; signals `envoy_cluster_upstream_cx_overflow` = seen and `envoy_cluster_upstream_rq_pending_overflow` = seen; timing `before_onset`. Ruled out: CFG-009 "trafficPolicy.connectionPool.tcp.maxConnections 100->200: pool_connections_lowered does not explain UO in this direction". Sources searched: git 3, gitops 0, k8s_audit 0, feature_flag 0. Tests: 4/4 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-21-a-corrected-both-fields.json`
- **Limitations:** fixture replay only. gitops, k8s_audit and feature_flag sources hold no events for A, so only the git path is exercised here.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-22 — B: the spike is attributed to the canary route, not the edge service; SEV-2; no page

- **Requirement:** R2 attribution, R3 impact and severity
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, `DATABASE_URL=memory://`, AI path: rules
- **Workload:** scenario B, Part I and corrected readings, fixture replay to the end (30000 request rows each)
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k "test_b_canary or test_b_cites" tests/unit/attribution/test_ranking.py tests/unit/attribution/test_evidence.py tests/unit/impact/test_impact.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** cause on the canary route, not on payments-api; user-visible indicator essentially unchanged; burn below the page threshold; SEV-2, no page.
- **Observed:** attribution in both readings: ATTRIBUTED, support supported, object `DestinationRule/ledger-service-canary`, field `subsets[canary].labels.version` v41 → v42, change ref CFG-016, failure mode NONE. Corrected reading: canary-route removed 4242 rows; user-visible 18 errors of 25758 (SLI 0.999301); budget consumed 18 (0.0069%); page false; detection `canary` only; severity **SEV-2**, reason "degradation confined to canary canary-route (15/15 failing); edge SLI not paging"; incident INC-0001 SEV-2. **Part I reading differs from the expectation:** canary-route removed 4080 rows; user-visible 181 errors of 25920 (SLI 0.993017); page **true**; two incidents opened (INC-0001 `canary` SEV-2 and INC-0002 `burn` SEV-1); severity of the burn incident **SEV-1**, reason "tier 2 fired: 6h 10.7x and 30m 10.7x >= 6x (page)". Tests: 4/4 passed (the tests check the corrected reading for severity).
- **Logs / metrics:** `docs/evidence/raw/ET-22-b-canary-sev2.json` (`observed.pipeline.part1` and `observed.pipeline.corrected`)
- **Limitations:** the "no page" part holds only for the corrected reading. In the Part I reading the edge burn is about 7x, and `config/slo.yaml` makes all four ladder tiers page, so tier 2 (≥ 6x) pages. The organiser case expects "burn rate below the page threshold"; this conflict is open (config decision, not changed here). The subset detail "15/15 failing" comes from the snapshot's window, not the whole run.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-23 — C: the limiter change is the cause; shed requests are not application failures; the shed rate is reported

- **Requirement:** R2 attribution, R1 indicator exclusions
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, `DATABASE_URL=memory://`, AI path: rules
- **Workload:** scenario C, Part I and corrected readings, fixture replay to the end (30000 request rows each)
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k test_c_limiter tests/unit/attribution/test_ranking.py tests/unit/attribution/test_evidence.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** shed requests excluded by the stated rule and counted; user-visible error rate shown separately; corrected: shed rate reported.
- **Observed:** both readings: ATTRIBUTED, support supported, failure mode RL, object `EnvoyFilter/gateway-local-ratelimit`, field `token_bucket.tokens_per_fill` 150 → 70, change ref CFG-018, signal `envoy_http_local_rate_limited` = seen. Exclusion `mesh-local-rate-limit` removed 9000 of 30000 rows; raw errors 9105; user-visible 105 errors of 21000 (error rate 0.005). Detection summary: "payments-api user-visible errors 0.6% (burn 6x); tier 3 fired: 1d 6x and 2h 6x >= 3x (assumption: sustained); shed rate 30% removed as rate-limited". Severity SEV-1, reason "tier 3 fired: 1d 6x and 2h 6x >= 3x (page)". Tests: 3/3 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-23-c-limiter-shed.json`
- **Limitations:** fixture replay only. The shed rate appears in the detection summary in both readings, not only in the corrected one. SEV-1 here comes from tier 3 paging under the four-tier ladder (same config question as ET-22).
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-24 — D: the retries change is explained; the budget is charged on user failures; amplification in both readings

- **Requirement:** R2 attribution, R3 impact
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, `DATABASE_URL=memory://`, AI path: rules
- **Workload:** scenario D, Part I and corrected readings, fixture replay to the end (32400 request rows each)
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k "test_d_retries or test_d_amplification" tests/unit/attribution/test_ranking.py tests/unit/impact/test_impact.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** `upstream_rq_retry` and `upstream_rq_total` shown; amplification computed with its counters; budget charged on the user-visible rate, not the internal one.
- **Observed:** both readings: ATTRIBUTED, support supported, failure mode URX, object `VirtualService/payments-to-ledger`, field `http[].retries.attempts` 0 → 2, change ref CFG-019, mechanism `retries_raised`, signal `envoy_cluster_upstream_rq_retry` = seen. SLI totals: seen 32400, raw errors 3600, retried-attempt removed 2400, user-visible 1200 errors of 30000 (error rate 0.04). Budget consumed 1200 (0.463%), the user-visible count, not 3600. Amplification: see ET-31. Tests: 4/4 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-24-d-retries-budget.json`
- **Limitations:** fixture replay only. The budget's allowed failures (259200) are computed from the configured objective, window and request rate.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-25 — E: no config cause; the faulty pod is named; the edge service is not blamed; radius = one replica

- **Requirement:** R2 attribution, R3 impact
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, `DATABASE_URL=memory://`, AI path: rules
- **Workload:** scenario E, Part I and corrected readings, fixture replay to the end (30000 request rows each)
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k "test_e_no_config or test_e_names or test_e_pod or test_e_radius" tests/unit/attribution/test_ranking.py tests/unit/attribution/test_attribute_cause.py tests/unit/attribution/test_evidence.py tests/unit/impact/test_impact.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** no config change blamed; the single failing pod named; payments-api not blamed; blast radius one replica.
- **Observed:** both readings: ATTRIBUTED, support supported, failure mode UC, cause kind pod, subject `payments-api-7d9f8c6b5-x4k2p`, reason "no config change explains it; one pod fails: payments-api-7d9f8c6b5-x4k2p (upstream connection terminated)"; sources searched git 0, gitops 0, k8s_audit 0, feature_flag 0. Detection `pod_health`: "pod payments-api-7d9f8c6b5-x4k2p unhealthy (MET-E5 restarts=7, MET-E6 ready=0); one replica of 6". User-visible 12 errors of 30000 (SLI 0.9996), page false. Radius: services `payments-api`, pods `payments-api-7d9f8c6b5-x4k2p` (one), routes `/v1/payments/charge`, `/v1/payments/status`. Severity SEV-2, reason "degradation confined to pod payments-api-7d9f8c6b5-x4k2p (one replica); edge SLI not paging". Tests: 5/5 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-25-e-pod-radius.json`
- **Limitations:** fixture replay only. The radius lists payments-api as the service the pod belongs to; the attribution itself names only the pod.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-26 — H: the failed rollback is named; rolling back again is refused and the incident escalates

- **Requirement:** R2 attribution, R6 (a failed remediation escalates rather than loops)
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, `DATABASE_URL=memory://`, AI path: rules; value rules from `config/safety.yaml`; plan step through the API (FastAPI TestClient, Ragib's plan service and safety chain)
- **Workload:** scenario H, Part I and corrected readings, fixture replay to the end (30000 request rows each); then `POST /incidents/{id}/plans` with `{}` (plan from the attribution), the same request again, and `GET` evidence bundle, `/system/status` and `/history/{id}`
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k "test_h_previous or test_h_attributes or test_failed_remediation or test_h_failed_rollback" tests/unit/attribution/test_ranking.py tests/unit/attribution/test_attribute_cause.py tests/unit/attribution/test_candidates.py tests/unit/api/test_plan_from_attribution_and_closure.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py ET-26`
- **Expected:** the change on the destination rule found and its previous value 0 flagged as invalid; the failed rollback is not retried; the incident escalates with the evidence bundle; status and history stay readable.
- **Observed:** both readings are identical. The ranking step alone says NEEDS_REVIEW (support correlated): raising maxConnections 0 → 20 (CFG-022) does not explain UH. With the recorded remediation attempt the attribution is ATTRIBUTED, support supported, failure mode UH, `DestinationRule/ledger-service`, change ref CFG-022, mechanism `pool_connections_lowered`, ruled out "pod crash", "timeout", "genuine upstream error". Reason: "failed remediation: the roll_back of DestinationRule/ledger-service at 2026-12-03T02:02:00+06:00 restored the prior revision of CFG-022 (maxConnections=0), below the minimum 1; LOG-H2 shows the upstream rejecting it. The prior revision is also broken, so rolling back again cannot help". Severity SEV-1 ("tier 1 fired: 1h 141x and 5m 141x >= 14.4x (page)"). Plan request `pool_limit_lowered` → HTTP 201, plan `refused`: `set_field` maxConnections = "0" refused by `value_sanity` ("setting maxConnections to 0 is below the minimum 1; it would block traffic"). Incident INC-0001 → ESCALATED with that reason. The same plan request again → HTTP 409 `INVALID_TRANSITION`. The evidence bundle has attribution, executions, history, impact, incident, missing and plans; `/system/status` and `/history/INC-0001` answer 200. Tests: 7/7 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-26-h-invalid-previous.json`
- **Limitations:** the failed rollback is the one recorded in the fixture context (`remediation_attempt`), not one our executor ran. The monitored service being down is shown by the fixture's metrics (`up` 0, 0 ready replicas); the check that our status and history stay readable runs in process, not with a stopped service container.
- **Commit:** d71e552
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T15:23:23Z

### ET-27 — A with spans, logs and revisions removed → UNATTRIBUTED, listing each missing item

- **Requirement:** R2 attribution (honest decline)
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, AI path: rules
- **Workload:** scenario A, corrected reading, with spans, log lines and change events removed in memory before analysis (fixtures untouched)
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k "test_a_without_spans or test_unattributed" tests/unit/attribution/test_ranking.py tests/unit/attribution/test_evidence.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** UNATTRIBUTED / NEEDS_REVIEW with each missing source listed; no invented evidence.
- **Observed:** decision UNATTRIBUTED, support insufficient, failure mode UNKNOWN, no claim; missing `no log lines`, `no trace spans`, `no change events`; reason "not enough evidence to name a cause: no log lines; no trace spans; no change events"; sources searched git 0, gitops 0, k8s_audit 0, feature_flag 0. Tests: 2/2 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-27-a-missing-sources.json`
- **Limitations:** the decline is shown on the ranking step (domain) with the data removed in memory. It is not shown through the full replay pipeline with sources switched off.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-28 — Right timing, no mechanism signal → "correlated with", NEEDS_REVIEW, never "cause"

- **Requirement:** R2 attribution
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, AI path: rules
- **Workload:** scenario A, corrected reading, with every metric value set to 0 in memory (fixtures untouched)
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k test_right_timing tests/unit/attribution/test_ranking.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** "correlated with", NEEDS_REVIEW, the change not called the cause.
- **Observed:** decision NEEDS_REVIEW, support correlated, no claim; reason "correlated with DestinationRule/ledger-service (CFG-014/CFG-014b), but the expected signal is absent (envoy_cluster_upstream_cx_overflow, envoy_cluster_upstream_rq_pending_overflow = 0): not called the cause"; CFG-014 and CFG-014b kept as an alternative. Tests: 1/1 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-28-a-signal-absent.json`
- **Limitations:** shown on the ranking step with the signal values zeroed in memory, not through the full pipeline.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-29 — Failing calls to one service + a change on a different object → that change is not the cause

- **Requirement:** R2 attribution
- **Label:** implemented
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv
- **Workload:** synthetic: calls to `fx-rates-service` failing; one change on `DestinationRule/fx-rates-cache` (a look-alike name)
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k test_look_alike tests/unit/attribution/test_candidates.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** the change on the other object is not a candidate.
- **Observed:** candidates `[]`; excluded EVT-1 with reason "DestinationRule/fx-rates-cache is not an exact match for the affected service(s): fx-rates-service". Tests: 1/1 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-29-other-object-not-cause.json` (also lists the ruled-out items of fixtures A and F)
- **Limitations:** synthetic input; no fixture scenario has a change on an unrelated object, so this is not shown on a replay.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-30 — Rephrased logs: the model path is unchanged; the rules path lowers support → NEEDS_REVIEW

- **Requirement:** R2 attribution, R8 AI step with fallback
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, `DATABASE_URL=memory://`; AI path: rules, and a test double standing in for the model adapter
- **Workload:** scenario A, Part I reading; log text reworded in memory (fixtures untouched). Rewording used:

  ```
  "disconnect/reset before headers. reset reason: overflow" -> "pool full, request rejected"
  ```
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k test_rephrased_logs tests/unit/attribution/test_attribute_cause.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** model path still classifies UO and attributes; rules path lowers support to NEEDS_REVIEW.
- **Observed:** original logs, rules path: ATTRIBUTED, supported, UO, target `DestinationRule/ledger-service`. Reworded logs, rules path: NEEDS_REVIEW, correlated, UO, no target, reason "correlated with DestinationRule/ledger-service, but the log text of LOG-A1, LOG-A2 does not confirm UO: not called the cause". Reworded logs, model path: ATTRIBUTED, supported, UO, target `DestinationRule/ledger-service`, produced by `fake-llm+rules`. Tests: 1/1 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-30-rephrased-logs.json`
- **Limitations:** the model path uses a test double (`fake-llm`), not Gemini or Qwen. It proves the wiring and the rules-path downgrade, not that a real model reads the reworded text correctly.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-31 — D amplification figures, Part I and corrected readings

- **Requirement:** R3 impact
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, `DATABASE_URL=memory://`
- **Workload:** scenario D, Part I and corrected readings, fixture replay to the end (32400 request rows each)
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k test_d_amplification tests/unit/impact/test_impact.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** Part I: internal error rate 0.12, amplification factor 3. Corrected: failed-attempt rate 0.111, 3 attempts per failed request, load amplification 1.08. Counters `upstream_rq_total` 32400, `upstream_rq_retry` 2400.
- **Observed:** both readings identical: user-visible 1200 errors of 30000 (rate 0.04); internal rate 0.12; attempts 32400; failed attempts 3600; `rq_total` 32400.0, `rq_retry` 2400.0; `part1_factor` 3.0; `failed_attempt_rate` 0.1111; `attempts_per_failed_request` 3.0; `load_amplification` 1.08; counters MET-D1, MET-D2; method "counters: attempts = envoy_cluster_upstream_rq_total (32400), retries = envoy_cluster_upstream_rq_retry (2400)". Tests: 2/2 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-31-d-amplification.json`
- **Limitations:** fixture replay only. When the retry counters are missing, the figures fall back to counting request rows by attempt number; that fallback is not exercised by D.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-32 — Errors on a service off the user path never make SEV-1

- **Requirement:** R3 severity
- **Label:** implemented
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv
- **Workload:** synthetic: 50 failing `settlement-service` rows, one successful payments-api row, a page tier fired; edge path `gateway-edge`, `payments-api`
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k test_et32 tests/unit/impact/test_impact.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** not SEV-1.
- **Observed:** radius services `[]`, off_edge `settlement-service`; severity SEV-3, reason "errors off the edge path; users are not affected", rule 4. Tests: 1/1 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-32-off-edge-not-sev1.json`
- **Limitations:** synthetic rows; no fixture scenario has failures only on settlement-service, so this is not shown on a replay.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-33 — Services sharing a namespace or team are not added to the blast radius

- **Requirement:** R3 impact
- **Label:** implemented
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv
- **Workload:** synthetic: payments-api failing on two routes; ledger-service in the same namespace and team, healthy
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k test_et33 tests/unit/impact/test_impact.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** only the failing service in the radius.
- **Observed:** radius services `payments-api`; routes `/v1/payments/charge`, `/v1/payments/status`; pods, merchants, callers and off_edge empty; ledger-service not listed. Tests: 1/1 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-33-radius-not-widened.json`
- **Limitations:** synthetic rows. The radius function never reads namespace or team, so the test shows the outcome; it cannot show every way a radius could be widened.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z

### ET-34 — The severity reason names tier, windows and factor

- **Requirement:** R3 severity
- **Label:** simulated
- **Owner:** Yeaser
- **Environment:** local, Windows 11, Python venv, `DATABASE_URL=memory://`
- **Workload:** scenarios A, B, D, E, H, Part I and corrected readings, fixture replay to the end
- **Steps:**
  1. `cd backend`
  2. `./.venv/Scripts/python -m pytest -q -p no:cacheprovider -k "test_a_is_sev1 or test_et34" tests/unit/impact/test_impact.py`
  3. `./.venv/Scripts/python ../tools/team/evidence_yeaser.py`
- **Expected:** a paging severity names the tier, both windows and the factor.
- **Observed:** A (both readings) SEV-1 "tier 1 fired: 1h 137x and 5m 137x >= 14.4x (page)"; D (both) SEV-1 "tier 1 fired: 1h 45.2x and 5m 45.2x >= 14.4x (page)"; H (both) SEV-1 "tier 1 fired: 1h 141x and 5m 141x >= 14.4x (page)"; B Part I SEV-1 "tier 2 fired: 6h 10.7x and 30m 10.7x >= 6x (page)". Non-paging cases name the subset instead: B corrected SEV-2 "degradation confined to canary canary-route (15/15 failing); edge SLI not paging"; E (both) SEV-2 "degradation confined to pod payments-api-7d9f8c6b5-x4k2p (one replica); edge SLI not paging". Tests: 2/2 passed.
- **Logs / metrics:** `docs/evidence/raw/ET-34-severity-reason.json`
- **Limitations:** the burn values come from the stored snapshot. The B Part I page is the config conflict described in ET-22.
- **Commit:** 2a22a62
- **Seed:** 20261203
- **Timestamp:** 2026-12-04T14:25:36Z
