# Progress — Ragib (track total: 34 points)

| Task | Points | Status (todo / doing / done) | Commit | Note |
|---|---|---|---|---|
| R1 | 3 | done | 9ea52d3 | errors (§12), events (§9), lifecycle State pattern + event-sourced incident; ET-40, ET-41 |
| R2 | 4 | done | feat/r2-persistence (4 commits) | ports + memory fakes, PostgreSQL event store/outbox/idempotency/UoW/projection, IncidentService, incidents/attribution/history API with §12 errors and 6.2 roles |
| R3 | 4 | done | feat/r3-safety | ladder, catalogue, plan builder/validator, 9-guard safety chain, autonomy, plans/approvals/edits/timeout API, rules-only GuardedReasoning |
| R4 | 4 | done | feat/r4-executor | shared ActionExecutor (idempotency, distinct 409s), outbox dispatcher with lease, idempotent simulated cluster, controller simulator (Argo CD self-heal + backoff, Flux, deny windows), fail-closed + FAULT_AUDIT_STORE_DOWN, decision status flags, `make demo-replay` |
| R5 | 3 | done | c7afacc, fb1bcf8, dca1e75 | verifier loop (cause removed vs symptom resolved, hold ticks), re-plan without repeating a step, compensate + escalate; closure with budget consumed/remaining, reopen, escalate/resume, evidence bundle |
| R6 | 4 | doing | 0ec83a7 | Gemini 3.8 Live via audio transcript + speech parser, breaker fallback to rules, fault adapter, AI status + model shown; spike transcripts in docs/evidence/raw. Missing: Qwen2.5 (Ollama) backup — lands at CP3 |
| R7 | 5 | done | feat/r7-r8-agent-guardrails | supervisor + 8 specialists (triage, investigator, attribution, impact, planner, executor, verifier, learner); ALLOWED_MOVES routing (AI suggests, code allows); typed toolbox through the R8 tool + budget guards; trajectories (agent_runs, agent_steps, agent_route_decisions); LangGraph and sequential runtimes on one core; live autonomy + kill switch (autonomy_changed / kill_switch_toggled); take over, one operator question, runner loop (off by default); ET-68, 69, 70a, 70c, 70d, 70e, 70i-70m. Suggester is rules (no LLM decides the next agent yet) |
| R8 | 4 | done | feat/r7-r8-agent-guardrails | five guardrail layers in code (input, tool, output, policy, budget); scenario Q injections flagged and never obeyed; scenario R: F1/F2 output, F3 tool, F4 policy, F5 budget then escalate; guardrail_violations + injection_flags tables, /guardrails API, scan loop; ET-66, ET-67, ET-70g, ET-70h |
| R9 | 3 | todo | — | |

**Done:** 27 / 34 points (79%) · R6 in progress (Qwen2.5 left) · R9 with Yeaser
**Final moment (Track 1, done):** agent flow graph - `GET /agent/graph` (map from ALLOWED_MOVES + the incident's path across agent runs, human approvals and the worker's verifier loop; forward / backward / refused moves) and `<AgentFlowGraph incidentId>` (React Flow, live while running, step-by-step replay, click a box for what it did) on the Agent page; branch `feat/agent-flow-graph`

**Last updated:** 07:10 BST, Sat 5 Dec
