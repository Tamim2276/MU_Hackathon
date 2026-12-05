# Final moment plan: three tracks in parallel

Judge feedback after Checkpoint 2:

1. **The frontend is too complex.** It should be simple for regular users and for beginners.
2. **The inputs are hard-coded.** We should be able to give our own input.
3. **Show the agent flow** as a graph: parent node to child nodes, sometimes backwards.

Also from the organisers' repo (`LotifurShabbir/pset_final`):

> "Judges may run `tools/make_fixtures.py` with another seed and rename identifiers. **Do not hard-code outcomes for record IDs.**"

So the judges will likely feed us data we have never seen. That decides the priorities.

Skipped on purpose: Qwen2.5 (Ragib) and the Docker / nginx setup, A7 and A11 (Ariful).

---

## Who does what

| Track | Owner | Goal | Main area (only this person edits it) |
|---|---|---|---|
| **1. Agent flow graph** | **Ragib** | The agent's path drawn as a live graph | `backend/.../routers/agent_graph.py`, `frontend/src/components/agent/flow/`, `frontend/src/api/agentGraph.ts` |
| **2. Own data + seed proof** | **Yeaser** | New data works; users upload or generate data | `backend/.../adapters/telemetry/fixture/`, `routers/scenarios.py`, `routers/runs.py`, new `routers/datasets.py`, `tools/fixtures_kit/` |
| **3. Simple UI + input screens** | **Ariful** | A beginner can solve an incident without help | `frontend/src/components/` (everything except `agent/flow/`), `Nav.tsx`, `frontend/src/app/`, `frontend/src/api/datasets.ts` |

**Rule:** you only edit files in your own area. If you need a change in someone else's area, message them. The two places where tracks meet are fixed by the contracts below, so everyone can start at once (Ariful builds against mock data until Yeaser's endpoints land).

---

## Shared contracts (agree on these first, do not change them without telling the others)

### C1. Agent graph: `GET /agent/graph?incident_id=INC-0001` (Ragib builds it, Ariful embeds it)

```json
{
  "nodes": [
    {"id": "supervisor", "kind": "hub", "label": "Supervisor"},
    {"id": "triage", "kind": "specialist", "label": "Triage", "tools": ["evaluate_slo"]},
    {"id": "waiting_human", "kind": "human", "label": "Waiting for a human"},
    {"id": "done", "kind": "end", "label": "Done"}
  ],
  "edges": [
    {"from": "triage", "to": "investigator", "situation": "users_hurt", "allowed": true}
  ],
  "path": [
    {"step": 1, "run_id": "AGR-0001", "from": "supervisor", "to": "triage", "situation": "new",
     "suggested": null, "allowed": true, "backward": false, "reason": "default move after new"}
  ],
  "runs": [{"id": "AGR-0001", "status": "waiting_human", "end_status": "AWAITING_APPROVAL"}]
}
```

- `nodes` and `edges` come from `ALLOWED_MOVES` in `domain/agent/routing.py`. Nothing is typed by hand.
- `path` is every route decision of every agent run on that incident, in order. `backward: true` marks a move to an earlier stage, for example verifier → planner.
- Without `incident_id`, `path` and `runs` are empty (just the map).

**Frontend export (Ragib):** `<AgentFlowGraph incidentId="INC-0001" />` from `frontend/src/components/agent/flow/AgentFlowGraph.tsx`. Ariful only places it on a page.

### C2. Datasets: where scenarios come from (Yeaser builds it, Ariful builds the screens)

Every scenario now belongs to a **dataset**:

- `bundled`: the files in `./fixtures`, as today.
- `seed-<n>`: generated in the app.
- `upload-<id>`: uploaded by a user.

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/datasets` | | `[{"id": "bundled", "label": "Organiser data (seed 20261203)", "source": "bundled", "seed": 20261203, "created_at": "...", "scenarios": 35}]` |
| POST | `/datasets/generate` | `{"seed": 7}` | `201` + the dataset (runs the organisers' generator). `400` if the seed is not a whole number |
| POST | `/datasets/upload` | multipart `file` (one fixture `.json`) | `201` + the dataset with 1 scenario. `422` with `{"errors": [{"field": "window.start", "problem": "missing"}]}` when the file is not in the official format |
| DELETE | `/datasets/{id}` | | `204` (not allowed for `bundled`) |
| GET | `/scenarios?dataset=seed-7` | | today's list plus a `"dataset"` field on every entry. Without the query: `bundled` only (nothing breaks) |
| POST | `/runs` | today's body plus optional `"dataset": "seed-7"` | as today. Missing `dataset` means `bundled` |

The scenario-list entry stays the same shape as today, plus `dataset`:

```json
{"dataset": "seed-7", "scenario": "A", "reading": "corrected", "kind": "corrected",
 "title": "Connection pool collapsed", "file": "scenario-A.compact.json",
 "counts": {"request_observations": 30000}, "requirements": ["R1"]}
```

Later, if time allows: `POST /datasets/custom` (the "create your own incident" form), C3 below.

### C3. Custom incident (optional, last): `POST /datasets/custom`

```json
{"name": "My test", "service": "ledger-service", "problem": "connection_pool_cap",
 "error_percent": 12, "starts_after_seconds": 60, "requests_per_second": 100,
 "change": {"object_kind": "DestinationRule", "object_name": "ledger-service",
            "field": "trafficPolicy.connectionPool.tcp.maxConnections",
            "previous_value": "100", "current_value": "10",
            "author": "someone@example.com", "message": "tune pool"}}
```

- `problem` is one of the mechanisms attribution already knows, or `"other"`. With `"other"` the AI must decline honestly (NEEDS_REVIEW).
- Returns a dataset with one scenario, like an upload.

---

## Track 1: Ragib, agent flow graph

**Goal:** a judge opens an incident and sees the agent's path as a graph. The parent node leads to child nodes, backward arrows show re-planning, and refused AI suggestions are visible.

### Backend (about 1 h)

1. New `routers/agent_graph.py` with `GET /agent/graph` (contract C1). The map is built from `ALLOWED_MOVES`, `SPECIALISTS`, `END_MOVES` and `AGENT_TOOLS`. The path is built from `agent_store.routes(run_id)` for every run of the incident, in time order.
2. `backward` = the target's stage comes before the source's stage in the pipeline order (triage < investigator < attribution < impact < planner < executor < verifier < learner).
3. Tests in `tests/unit/agent/test_agent_graph.py`:
   - The map's edges equal `ALLOWED_MOVES`.
   - The A run path ends at `waiting_human`.
   - Scenario D at L3 with a failed verification has a `backward` edge verifier → planner (reuse the ET-70m setup).
   - A refused suggestion shows `allowed: false`.

### Frontend (about 2–3 h)

1. `npm install @xyflow/react` (React Flow, MIT licence). It is the only new package.
2. `components/agent/flow/AgentFlowGraph.tsx`:
   - Supervisor in the middle, specialists in pipeline order, plus human-gate and end nodes.
   - **Grey** edges are allowed moves. **Coloured and numbered** edges are the path taken. **Curved backward arrows** show going back. **Red dashed** edges mean "AI suggested X, code refused".
   - Node colour by state: not visited / visited / current (pulsing) / waiting for a human.
3. **Click a node** to open a side panel. It says in plain words what this agent did: tools called, inputs, outputs, guardrail checks, time and tokens. It reuses `/agent/runs/{id}/trajectory`.
4. **Live and replay:** while a run is active, poll every 2 s and pulse the current node. Afterwards a ▶ button replays the path step by step.
5. Use it on the `/agent` page. Tell Ariful when the export is ready so he can put it on the incident page.
6. Tests in `components/agent/flow/AgentFlowGraph.test.tsx` with a mock graph JSON.

**Done when:** scenario D at L3 shows the full path, including the backward arrow verifier → planner, and clicking any node explains it in plain words.

**Branch:** `feat/agent-flow-graph`

---

## Track 2: Yeaser, own data and the seed proof

**Goal:** our answers are right on data we have never seen, and users can upload or generate data in the app.

### Step 0: seed proof (about 1.5 h). Do this first; it is the biggest risk.

1. Copy `tools/make_fixtures.py`, `tools/check_fixtures.py` and `tests/check_cases.py` from `LotifurShabbir/pset_final` into `tools/fixtures_kit/`. They need nothing but Python.
2. Generate seeds 7 and 42 into a temporary folder and run A–R on each, with `fixtures_dir` pointed at it.
3. Compare with the organisers' `tests/acceptance/cases-part1.json` and `cases-part2.json`.
4. **Renamed IDs test:** in one fixture, rename record IDs, commit SHAs, authors and pod names, then check that attribution still finds the cause.
5. Fix every hard-coded ID, SHA, name or number you find. Search the code for them.
6. Save the results in `docs/evidence/raw/seed-proof-<date>.md` ("seed 7: X of Y cases match, …") and add a `make seed-proof` target in `mk/yeaser.mk`.

### Step 1: datasets backend (about 2.5 h)

1. `FixtureCatalogue` learns about datasets:
   - `bundled` = `fixtures_dir`.
   - Generated and uploaded sets go under `data/datasets/<id>/`. Add `data/` to `.gitignore`.
2. `routers/datasets.py`, contract C2:
   - **generate:** run the generator with `--seed n --out data/datasets/seed-n`, then the organisers' check script. On failure, return `422` with its output.
   - **upload:** validate the file against `docs/FIXTURE_FORMAT.md` (compact Part I/corrected, or advanced/variant shape). Return one clear error per field.
   - **list** and **delete**.
3. `GET /scenarios?dataset=` and `POST /runs` with `dataset`. Store the dataset id on the run so evidence pages and history show where the data came from.
4. Tests:
   - Generating seed 7 lists the same 35 scenarios as `bundled` (8 Part I, 8 corrected, 9 advanced, 10 variants).
   - A bad upload returns `422` with field errors.
   - A run on `seed-7` A opens an incident with the right cause.

### Step 2 (optional, last): custom incident (contract C3)

- Build a small fixture from the form fields and reuse the upload path.
- `"other"` must end in NEEDS_REVIEW.
- A commit message with an injection must be flagged by the R8 guardrails.

**Done when:** in the app, typing seed 7, generating it, and running scenario A opens an incident with the correct cause; and the seed-proof report exists.

**Branch:** `feat/datasets-and-seed-proof` (Step 0 fixes can go in their own PR first: `fix/no-hard-coding`).

---

## Track 3: Ariful, simple UI and the input screens

**Goal:** someone with no SRE background opens the app and knows what to do at every step.

### Step 1: navigation and the Try it page (about 1.5 h)

1. Menu: **Home · Try it · Incidents · Agent**, with Config, Learn, Releases and System under **Advanced ▾**.
2. New **Try it** page (`app/try/page.tsx`) with three big cards:
   - **① Run a sample.** Today's scenario list in plain words, with a default speed and no "reading" choice in beginner mode.
   - **② Use new data.** "Generate with a seed" (a number box and a button) and "Upload a file" (drag and drop, field errors shown next to the field). A dataset picker shows `bundled / seed-7 / upload-…`.
   - **③ Create your own incident.** The form from contract C3. Hide it until Yeaser's endpoint exists.
3. `api/datasets.ts` plus mock JSON for contract C2, so this works before the backend lands. Switch to the real API when Yeaser says it is merged.

### Step 2: the incident page as a story (about 2 h)

1. A **step bar** across the top: `① What happened → ② Why → ③ Who is affected → ④ Fix plan → ⑤ Approve → ⑥ Is it fixed?`. It is computed from the incident status, with the current step highlighted.
2. A **"What should I do now?"** card with one main button, chosen from the status. For example AWAITING_APPROVAL → "Approve the fix", EXECUTING → "Wait: the fix is being applied", RESOLVED → "Close the incident".
3. Each step shows a short plain-language summary. The existing tabs move under **"Show details"** for experts, with no logic removed.
4. Agent section: place Ragib's `<AgentFlowGraph incidentId=… />` when it is ready (a placeholder until then).

### Step 3: beginner mode (about 1 h)

1. A **Beginner / Expert** switch in the top bar, beginner by default, remembered in `localStorage`.
2. Beginner mode:
   - **Plain words:** "12% of payments are failing" instead of "burn 14.4×, tier 1".
   - **"?" tooltips** on terms, from one small glossary file.
   - **Roles:** the role is asked only when an action needs it ("To approve, act as SRE on-call").
3. Home page: **"New here? Try it in 3 steps"**, and empty states that say what to do next.
4. Your own name instead of `demo-sre` (one text box, saved locally, sent as `X-Actor`).

**Done when:** a teammate who has never seen the app runs scenario A from the Try it page and approves the fix without asking anything.

**Branch:** `feat/simple-ui`

---

## Timeline (start together)

| Time from start | Ragib (Track 1) | Yeaser (Track 2) | Ariful (Track 3) |
|---|---|---|---|
| 0:00–0:15 | **Everyone:** read this file, agree on contracts C1–C3, create branches | | |
| 0:15–1:30 | `GET /agent/graph` + tests | Seed proof: generate seeds 7 and 42, compare | Nav + Try it page on mock data |
| 1:30–3:00 | Graph component, colours, backward arrows | Fix hard-coding found; report | Incident story page: step bar + "do now" card |
| 3:00–4:00 | Node side panel, live + replay | Datasets backend: generate + list | Beginner mode + glossary + tooltips |
| 4:00–5:00 | Tests, use on `/agent`, hand the export to Ariful | Upload + validation + runs on a dataset | Switch Try it to the real API; place the graph |
| 5:00–6:00 | **Everyone:** merge in order 2 → 1 → 3, full run of the demo below, fix what breaks | | |
| Then | Help where needed | Custom incident (C3) if time | Polish, custom-incident form if C3 exists |

**Merge order:** Track 2 first (the backend change to `/runs`), then Track 1, then Track 3 (it uses both). Each PR must pass `make test`, `make lint` and the frontend `npm test -- --run` + `npm run build` before merging. Rebase on `main` before opening the PR.

---

## Final demo for the judges (check this together at the end)

1. **Home** → "Try it in 3 steps".
2. **Try it → Use new data → seed 7 → Generate.** Run scenario A on it.
3. The incident opens. The **step bar** shows ① → ②, and the cause is found on data we never saw.
4. Open the **agent graph**: Supervisor → Triage → Investigator → … → Waiting for a human. Click Attribution: it shows in plain words what it did.
5. **"What should I do now?" → Approve.** The graph continues: executor → verifier → learner → done.
6. **Scenario D at L3:** the action runs, users don't recover, and the **backward arrow** verifier → planner appears.
7. **Upload** a file with an injection in a commit message: it is flagged, never obeyed.
8. Switch to **Expert** mode: every detail is still there.

---

## Rules for these hours

- Do not merge anything straight into `main`. Use one PR per track; another member checks it.
- Do not hard-code IDs, SHAs, names or expected numbers in application code. Expected values belong only in tests.
- Before your PR: `make test`, `make lint`, and `cd frontend && npm test -- --run && npm run build`.
- If a contract has to change, post it in the team chat before you change it.
- Update your own `progress/<name>.md` when a step is done.
