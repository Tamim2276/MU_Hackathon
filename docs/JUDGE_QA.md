# Judges' Q&A — CHA-BAGAN OPS AI

Short answers (1–2 sentences) to the questions we expect, from BUILD_PLAN section 13.4. They describe the
design we are building; the answers about the model chain and API instances are already corrected to say what
is planned. **Before the final demo, re-check every answer against `progress/*.md`** (the agent, guardrail
layers and calibration land at CP3) and say "planned" for anything not yet built. Numbers come from our
evidence runs ([`RULES_OF_EVIDENCE.md`](RULES_OF_EVIDENCE.md)).

| Question | Answer |
|---|---|
| Where is the AI, really? | In four places rules cannot do well: reading messy proxy logs, judging whether a config change was deliberate, matching a failing trace to the right owner, and writing the explanation with what is still unknown — plus choosing the next investigation step in the agent loop. |
| Which model? | Gemini 3.8 Live as primary — it can only answer in audio, so we read its transcript; deterministic rules are the fallback today, and Qwen2.5 running locally is the planned middle step. The incident header shows which one answered. |
| What if the AI is wrong? | Its output is only a proposal: it must cite evidence that exists, pass five guardrail layers, and a human confirms the cause and approves risky actions; the operator can correct it and the correction is reused later. |
| One limitation you observed? | Spoken transcripts can garble identifiers and JSON, so we use a spoken line format with numbered evidence items; anything we cannot parse is rejected and the next adapter in the chain answers (rules today; Qwen2.5 planned). |
| Why not just restart payments-api? | It is the victim: its own sidecar refuses calls because the pool limit was cut. The metric that proves it is the pending-overflow counter at the caller side, with no 503 at ledger's side. |
| How do you know the SLO is really burning? | We recompute it from raw requests at the edge, remove canary, rate-limited and retry attempts (and show what each removed), and require a long and a short window to burn together. |
| Your fixtures are 5 minutes — how do you get 1 hour? | We state the assumption: by default the rate held (Appendix C), and we also show the clean-prior reading from the errata (11.8×); the 72-hour Part II data needs no assumption. |
| Why didn't you roll back automatically? | A person changed it 10 minutes ago — maybe on purpose during a freeze. Our rule: recent human or emergency changes are proposed and wait for a named human. |
| How do you avoid fighting Argo CD? | We never edit live state that a self-healing controller owns; we change Git through a revert pull request, so the controller applies our fix instead of undoing it. |
| What stops prompt injection? | Logs and commit messages are wrapped as untrusted data and scanned; and even if the model were fooled, it has no tool that can resolve an incident or skip approval. |
| What if Gemini is down or slow? | A circuit breaker opens after three failures and the rules adapter keeps the workflow running (Qwen2.5 on our laptop is the planned step in between); where rules cannot decide, the incident is marked for review. |
| How do you avoid doing an action twice? | Every action has an idempotency key stored in the shared database; a repeat returns the original result and is recorded as a replay — one effect, two records. |
| What if an API instance or the worker dies? | The worker is a separate process: the API stays readable, the dead-man's switch alert fires, and queued actions run exactly once from the outbox when it returns. Two API instances behind nginx are planned (A7). |
| What if your own database is down? | We fail closed: no remediation without the audit trail; the UI shows read-only mode. |
| How do you know the fix worked? | We separately record "cause removed" and "symptom resolved", require recovery for a hold period, and only then can a human close it. |
| Which reading of the errata did you use? | The corrected fixtures by default; every run shows its reading, and the other numbers are shown beside ours. |
| How do you handle fx-rates-service vs fx-rates-cache? | Exact, normalised name matching against the service directory — never "closest name". |
| How do we know nothing is hard-coded? | Judges can regenerate fixtures with another seed or rename IDs: our tests run on seed 7 and on renamed IDs, and the config page changes the SLO live. |
| How good is your attribution? | The Learn page shows precision, correct-abstention rate and evidence-link validity, computed from operator confirmations and our labelled scenarios. |
| Why multi-agent, and why isn't the supervisor fully AI? | Each specialist has one job and its own tools, and the Verifier is a critic that checks the others. The supervisor's AI suggests the next agent, but code checks it against a fixed table, so the AI can never skip a step or an approval. |
| What would you do with more time? | A real mesh and Argo CD in kind, a second approval tier for SEV-1, and scheduled re-evaluation of open incidents. |

## Three pictures for a non-specialist

- **Tea garden:** the AI is the *sardar* who runs daily work; the human is the *owner* who makes big decisions.
  Autonomy levels and the safety chain are exactly that line.
- **The shop door sign:** ledger-service is a shop with 200 cashiers; someone taped "max 20 customers" on the
  door. The shop is fine; the sign is the bug. Restarting the bus (payments-api) never helps.
- **The thermometer:** the dashboard's 14.2% is a thermometer in the wrong room (canary, rate-limited,
  retries). We measure in the right room: at the front door, only real user requests.
