# CHA-BAGAN OPS AI

An AI on-call engineer for a payments platform on a service mesh. It answers the three questions of the
challenge with evidence: **is the SLO really burning?** · **which exact change broke it?** · **is it safe to
fix on its own?** — and when a human or another controller owns the outcome, it proposes and waits instead
of acting.

AI Builders Hackathon 2026, Grand Finale · Team: **Ariful · Yeaser · Ragib**.
The team plan and contract is [`BUILD_PLAN.md`](BUILD_PLAN.md); judges' questions are answered in
[`docs/JUDGE_QA.md`](docs/JUDGE_QA.md); every measured claim is in
[`docs/RULES_OF_EVIDENCE.md`](docs/RULES_OF_EVIDENCE.md).

> **Frozen commit:** `TODO at freeze (git rev-parse HEAD)` — no source, prompt, model or config change after it.

---

## Contents

1. [What it does](#1-what-it-does)
2. [Architecture](#2-architecture)
3. [Setup](#3-setup)
4. [Configuration](#4-configuration)
5. [Running it](#5-running-it)
6. [Demo roles and the demo path](#6-demo-roles-and-the-demo-path)
7. [Reset and seed](#7-reset-and-seed)
8. [The AI and where rules decide](#8-the-ai-and-where-rules-decide)
9. [Swapping an adapter live](#9-swapping-an-adapter-live)
10. [Readings and assumptions](#10-readings-and-assumptions)
11. [Tests](#11-tests)
12. [Evidence](#12-evidence)
13. [Status and known limitations](#13-status-and-known-limitations)
14. [External dependencies and attribution](#14-external-dependencies-and-attribution)

---

## 1. What it does

The platform replays the organiser's fixtures like live traffic (nothing is pre-computed), and for every
incident it walks one recorded chain:

| Stage | What happens | Where you see it |
|---|---|---|
| **Observe** | Honest user-visible SLI at the edge: canary, rate-limited and retried attempts are excluded and *counted per rule*; multi-window burn; error budget | Dashboard, incident Overview tab |
| **Detect** | An incident opens the moment a burn tier fires (two windows together) | Incidents list |
| **Attribute** | The cause is an object + field + old → new + change event, backed by a metric, a log and a span, with what was ruled out — or an honest "not attributed" listing what is missing | Cause tab, evidence viewer |
| **Impact** | User-visible vs internal errors, retry amplification (both readings), blast radius; severity from measured impact | Impact tab |
| **Decide** | A recovery ladder (least invasive first) and a 9-guard safety chain; every verdict is stored | Plan & actions tab |
| **Act** | A named human approves the exact action; execution goes through an outbox with an idempotency key — sending it twice gives one effect and two records | Plan & actions tab |
| **Verify** | "Cause removed" and "symptom resolved" recorded separately, held for a period; only then can a human close, with the budget used | Verify & close tab |
| **Record** | Every decision is an event in an event store; nothing is overwritten | History tab |

The platform also watches itself: its own metrics and SLO, a worker heartbeat (dead-man's switch), three
alerts that fire and clear with evidence, and a live ↔ backup telemetry failover (System page).

## 2. Architecture

Clean / hexagonal: the **domain** and **application** layers import no framework, driver or SDK; everything
outside the core is an adapter behind a port. An architecture test (`make arch`, part of `make test`) fails
the build if that rule breaks. Decision record: [`docs/adr/0001-hexagonal-architecture.md`](docs/adr/0001-hexagonal-architecture.md).
Diagrams: [`docs/c4/context.md`](docs/c4/context.md), [`docs/c4/container.md`](docs/c4/container.md).

```
backend/src/chabagan/
  domain/        telemetry · slo · attribution · impact · lifecycle · safety · ...   (standard library only)
  application/   ports/ (the contracts) · usecases/ · pipeline/ · agent/             (no frameworks)
  adapters/      fixture + live telemetry · SQLAlchemy persistence · reasoning (Gemini Live, rules, fault)
                 · simulated cluster · observability (Prometheus / OpenTelemetry)
  entrypoints/   api/ (FastAPI routers, auto-discovered) · worker/ (loops, auto-discovered) · wiring/
frontend/        Next.js operator console (TypeScript strict, TanStack Query, Tailwind)
config/          slo.yaml · safety.yaml · agent.yaml · platform.yaml   — every threshold lives here
stack/           organiser's OTel Collector / Prometheus / Loki / Tempo / Grafana, extended (A9)
```

Processes: **API** (FastAPI, stateless — several instances can share the database), **worker** (replay,
detection, attribution, dispatch, verification, heartbeat, alerts), **PostgreSQL** (telemetry store, event
store, projections, outbox, idempotency keys), **UI** (Next.js). The UI calls the API under `/api` on its own
origin, so no CORS is needed.

## 3. Setup

Needs: **Python 3.12**, **Node 22**, **Docker** (for PostgreSQL and the observability stack).
Dependencies are pinned: `backend/requirements.lock` and `frontend/package-lock.json`.

```bash
cp .env.example .env               # put GEMINI_API_KEY here; .env is git-ignored — never commit it
make setup                         # venv from backend/requirements.lock + `npm ci` in frontend/
# the UI calls /api on its own origin; the Next.js server forwards it to the API on :8000
printf 'NEXT_PUBLIC_API_MOCK=0\nNEXT_PUBLIC_API_BASE=/api\nAPI_PROXY_TARGET=http://localhost:8000\n' > frontend/.env.local
```

**Windows (no `make`):** `powershell -ExecutionPolicy Bypass -File tools\team\run_windows.ps1 -Setup`
does the setup once and then starts everything (see [5](#5-running-it)).

## 4. Configuration

All behaviour is configuration, not constants ("judges will change the SLO"). Each file is validated on load.

| File | Owner | What it controls |
|---|---|---|
| `config/slo.yaml` | Yeaser | objective, window, exclusion rules, burn-rate ladder (tiers, windows, factors, page/ticket), long-window assumption, severity policy |
| `config/safety.yaml` | Ragib | guard order, 30-minute human hold, emergency pattern `^EMERGENCY-`, value rules, action catalogue |
| `config/agent.yaml` | Ragib | reasoning chain (Gemini Live → rules), breakers, autonomy levels, budgets, approval timeout, injection patterns |
| `config/platform.yaml` | Ariful | telemetry mode (`fixture` · `live` · `failover`), live URLs, query rate limit, own SLO, alert thresholds |

Environment (`.env`, from `.env.example` — placeholders only):

| Variable | Meaning |
|---|---|
| `DATABASE_URL` / `TEST_DATABASE_URL` | PostgreSQL (local development login `chabagan/chabagan`, not a secret) |
| `GEMINI_API_KEY` | primary model key — never committed |
| `CONFIG_DIR`, `FIXTURES_DIR` | where config and fixtures are read from (judges may point `FIXTURES_DIR` at regenerated fixtures) |
| `APP_VERSION`, `INSTANCE_ID` | shown in every response header (`X-App-Version`, `X-Instance-Id`) and the top bar |
| `FAULT_AUDIT_STORE_DOWN=1` | demo fault: the audit store is unwritable → remediation refused, READ-ONLY banner (14C-2) |
| `FAULT_REQUEST_PATH_DOWN=1` | demo fault: the SLI request path fails → the metrics path answers (14C-1, SLI level) |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | when set, the platform's own spans go to the Collector |

## 5. Running it

```bash
make db-up        # PostgreSQL 16 in Docker (data survives restarts: volume pgdata)
make api          # API on :8000        → http://localhost:8000/docs (Swagger), /healthz, /readyz, /metrics
make worker       # all background loops
make fe           # UI on :3000         → http://localhost:3000
```

Windows: `powershell -ExecutionPolicy Bypass -File tools\team\run_windows.ps1` opens the API, worker and UI
in three windows after starting PostgreSQL; add `-ReadOnly` to start the API in the READ-ONLY demo mode.

Observability stack (A9, optional): `docker compose -f stack/docker-compose.yml up -d` — Collector :4318,
Prometheus :9090, Loki :3100, Tempo :3200, Grafana **:3001**. Then set `telemetry.mode: failover` in
`config/platform.yaml` and feed it with `python tools/team/fixture_exporter.py I --run-id RUN-…` and
`python tools/team/replay_live.py I --run-id RUN-… --shift-to-now`.

## 6. Demo roles and the demo path

Pick the role in the top-right **Acting as** menu (sent as `X-Role` / `X-Actor` on every call). Buttons a role
may not use are disabled and say which role can (permission matrix, BUILD_PLAN 6.2).

| Role | Can |
|---|---|
| SRE on call | replay, confirm/correct the cause, change severity, approve, execute, close, kill switch |
| Platform engineer | all of the above + change the SLO config + release the app |
| Service owner | view, confirm/correct/decline the cause |
| Engineering manager | view, change severity, kill switch |

The demo path needs no typed IDs: **Scenarios** → replay *A* (corrected reading, speed 10×) → the runs table
links the incident it opened → the incident page opens on the tab where the next human step is
(Plan, Verify & close, or Cause) → **History** shows every event.

Use speed **10×** for a live demo: at higher speeds the scenario clock passes the 30-minute human-change hold
before you reach the Plan tab, and verification can time out.

## 7. Reset and seed

`make db-reset` drops and recreates the schema and seeds the demo users and settings (development only).
Tables are created on startup (`create_all`, idempotent); old runs and incidents are never deleted by a new
replay. Every replay is a new run (`RUN-0001`, `RUN-0002`, …).

## 8. The AI and where rules decide

| AI does | Input | Output (validated) | Rules still decide |
|---|---|---|---|
| classify proxy log lines | untrusted log text (+ structured flags) | failure-mode hints | when flags exist, a disagreement is flagged for review |
| judge a change's intent | diff, commit message, author kind, age, emergency pattern, operator corrections | deliberate / mistake / unclear + reasons | the emergency guard is config-based; the model can add caution, never remove it |
| match a failing trace to its owner | spans, dependency graph, service directory | caller, constrained callee, ruled-out look-alikes | exact-name matching stays a rule |
| write the explanation | facts of the attribution | narrative + unresolved questions | the narrative never changes the decision |

**Models:** Gemini 3.8 Live is primary — it can only answer in audio, so the adapter reads its output
transcript and a speech parser maps spoken lines to closed values; anything it cannot parse is rejected.
A deterministic rules adapter is the last resort, so the workflow never stops. Every answer passes the same
output checks, and the incident header shows which model answered (and what it fell back from).

**Safety outside the model:** logs, commit messages and span attributes are wrapped as untrusted text and
shown in the UI as plain text, never HTML; injection patterns are flagged. No tool can resolve an incident or
skip an approval, whatever the model says.

**Observed limitation:** spoken transcripts can garble identifiers and JSON; the spoken-line protocol with
numbered evidence items is our answer, and the spike transcripts are in `docs/evidence/raw/gemini-spike-*.txt`.

## 9. Swapping an adapter live

Change one line, restart the API and worker, replay the same scenario:

| Port | Switch | Values |
|---|---|---|
| Telemetry (metrics, logs, traces) | `config/platform.yaml → telemetry.mode` | `fixture` · `live` · `failover` |
| Remediation | `config/platform.yaml → remediation.adapter` | `simulated_cluster` · `git_pr` |
| Reasoning | `config/agent.yaml → reasoning.adapter` | `llm` · `rules` · `fault` |

`fault` replays the organiser's bad model outputs (scenario R) so each guardrail layer can be seen rejecting one.

## 10. Readings and assumptions

1. **Fixtures:** `fixtures/corrected/` by default (Part II needs the corrected readings); a run can pick
   `part1`. Every run shows which reading it used.
2. **Long windows on 5-minute fixtures:** default `sustained` (Appendix C); the clean-prior numbers
   (Section 17 item 5) are always shown next to it on the Overview tab.
3. **Tiers 3–4:** page by default (FAQ), configurable to ticket (Section 17 item 11).
4. **Amplification:** both definitions shown (Section 17 item 4).
5. **Timing:** commit, merge and sync times recorded separately (Section 17 item 10).
6. **Scenario H:** per the statement, a failed remediation escalates with an evidence bundle.

## 11. Tests

```bash
make test        # fast suite: unit + contract + architecture (run after every change)
make test-int    # PostgreSQL repositories and API routes (needs make db-up)
make test-accept # scenario runs A–R in-process
make test-all    # all of the above + frontend tests
make lint        # ruff + eslint + prettier (also in CI)
cd frontend && npm test -- --run
```

Judges can regenerate fixtures with another seed or rename identifiers: nothing in application code names a
scenario's objects, IDs, commits or authors; expected numbers live only in tests.

## 12. Evidence

[`docs/RULES_OF_EVIDENCE.md`](docs/RULES_OF_EVIDENCE.md) has one entry per claim with its label —
**implemented** (a test passes), **simulated** (fixture replay or injected fault), **measured** (from the
running stack), **proposed** (designed, not working end to end) — plus environment, steps, expected,
observed and limitations. Raw outputs are in `docs/evidence/raw/`. Stamp a run's environment with
`python tools/team/stamp_evidence.py` (commit, Python/Node/Docker versions, lock-file hashes).

## 13. Status and known limitations

Status is kept per person in `progress/*.md`. At the time of writing:

| Area | State |
|---|---|
| Part I chain R1–R6 (observe → attribute → impact → plan → approve → execute → verify → close) | built, API + UI |
| Platform self-observability (own metrics and SLO, dead-man's switch, three alerts, System page) | built (A8) |
| Live telemetry (Collector with `prometheus` receiver, Prometheus/Loki/Tempo adapters, failover, rate limit) | built (A9); live stack exercised only with recorded HTTP in tests |
| Bounded agent (LangGraph supervisor + specialists), guardrail layers, Q and R | in progress (R7, R8) |
| 72-hour SLOs, advanced attribution I–Q, calibration | in progress (Y7–Y10) |
| Two API instances behind nginx, rolling release and rollback of our own app | planned (A7, A11) |
| Qwen2.5 local backup model | planned (R6) |

Known limitations we state plainly:

- Fixtures are 5 minutes long for Part I; long burn windows rely on the stated assumption (section 10).
- The world (cluster, Git, GitOps controllers) is simulated; remediation never touches a real cluster.
- On Windows the `make` targets need an equivalent command (the Windows start script covers the demo).
- Any result not listed in the Rules of Evidence should be treated as unverified.

## 14. External dependencies and attribution

- **Organiser material**, copied unchanged from <https://github.com/LotifurShabbir/pset_final>: `fixtures/`,
  `tools/*.py`, `tests/acceptance/`, `tests/check_cases.py`, `starter/`, `docs/statement/`, `docs/diagrams/`,
  `docs/examples/`, and `stack/` (which we extended: a `prometheus` receiver and Grafana on :3001).
- **Backend:** FastAPI, Pydantic, SQLAlchemy, psycopg, httpx, PyYAML, LangGraph, google-genai, OpenTelemetry,
  prometheus-client; tests with pytest, hypothesis, respx; import-linter and ruff.
- **Frontend:** Next.js, React, TanStack Query, Tailwind CSS, date-fns-tz, lucide-react; tests with Vitest
  and Testing Library.
- **Infrastructure:** PostgreSQL 16, OpenTelemetry Collector, Prometheus, Loki, Tempo, Grafana (all via Docker).
