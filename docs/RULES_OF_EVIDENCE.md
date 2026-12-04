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
| ET-20 | A (Part I): change on the destination rule, field + old → new + commit identified; evidence has ≥ 1 metric, log and span | | todo |
| ET-21 | A (corrected): both fields of the same commit; older revision ruled out | | todo |
| ET-22 | B: spike attributed to the canary route, not to the edge service; SEV-2; no page | | todo |
| ET-23 | C: limiter change; shed requests are not application failures; shed rate reported | | todo |
| ET-24 | D: retries change explained; budget charged on user failures; amplification both readings | | todo |
| ET-25 | E: no config cause; the faulty pod named; edge service not blamed; radius = one replica | | todo |
| ET-26 | H: config change identified; invalid previous value flagged | | todo |
| ET-27 | A with spans, logs and revisions removed → UNATTRIBUTED / NEEDS_REVIEW listing each missing item | | todo |
| ET-28 | Right timing, no mechanism signal → "correlated with", NEEDS_REVIEW, never "cause" | | todo |
| ET-29 | Failing calls to one service + a change on a different object → that change is not the cause | | todo |
| ET-30 | Rephrased logs: LLM path unchanged; rules path lowers support → NEEDS_REVIEW | | todo |
| ET-31 | D amplification figures, Part I and corrected readings | | todo |
| ET-32 | Errors on a service off the user path never make SEV-1 | | todo |
| ET-33 | Services sharing a namespace or team are not added to the blast radius | | todo |
| ET-34 | Severity reason names tier, windows and factor | | todo |

### Other owners

Ragib (R1–R9) and Ariful (A3–A11) entries are added here in the same table
shape as their features land. Section 3.1 rows 14A–14D must all appear before freeze.

## Entries

<!-- Add entries below, in ET order. -->
