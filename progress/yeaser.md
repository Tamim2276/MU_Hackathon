# Progress — Yeaser (track total: 33 points)

| Task | Points | Status (todo / doing / done) | Commit | Note |
|---|---|---|---|---|
| Y1 | 1 | done | 7863c6b + 4519a4e | settings, validated SLO config, time/ids; lock file installs on Windows (uvloop marker) |
| Y2 | 4 | done | 4519a4e | fixture readers (Part I, corrected, advanced + OTLP ACL, 4 change sources), memory + SQL store with natural-key dedupe, runs + scenario clock, replay ticker, tail generator; ET-11…ET-14 |
| Y3 | 4 | done | 4519a4e | exclusions, request + metrics path, ladder, 3 assumptions, budget, snapshot, `tests/fakes/analysis.py`; ET-01…ET-10, ET-15, ET-16 |
| Y4 | 3 | done | 4519a4e | config versions + PATCH /slo, indicators API + recompute, detector loop, dashboard_data; ET-04, ET-05, ET-17 (SQLite file stand-in; Postgres run pending) |
| Y5 | 5 | done | (this commit) | failure modes, mechanism catalogue, candidates from all sources, rank + ruled-out + honest decline, evidence linker, AttributeCause via ports + GuardedReasoning + IncidentCommand, attribution loop, /evidence /observations /revisions /query; ET-20…ET-30 |
| Y6 | 3 | done | (this commit) | impact + severity by policy; D amplification both readings; B/E SEV-2 subset, A SEV-1, alert grouping; ET-31…ET-34 |
| Y7 | 4 | done | 565917c | 72 h SLO evaluator; ET-71…ET-77 |
| Y9 | 3 | done | 565917c | correlate, SLI path failover, query budget; ET-78…ET-84, ET-98a |
| Y8 | 4 | done | 565917c | four change sources, principals, ranking by mechanism for I–Q and variants; ET-85…ET-91 |
| Y10 | 2 | done | (this commit) | GET /calibration (precision, correct abstention, evidence-path validity) + `tests/acceptance/our_labels.json`; corrections store + GET/POST /corrections, reused by intent with `influenced_by`; `make evidence-scenarios` (A–H both readings → docs/evidence/raw/scenarios-*.json/.md); ET-92, ET-93, ET-105. Open: B Part I is SEV-1, Appendix A says SEV-2 (listed in the report) |

**Done:** 33 / 33 points (100%)
**Last updated:** 2026-12-05 (Y7–Y10 done; final-moment Track 2 steps 0, 1 and 2 done)

## Final-moment plan, Track 2: own data + seed proof (branch `feat/datasets-and-seed-proof`)

| Step | Status | Note |
|---|---|---|
| 0 seed proof | done | `tools/fixtures_kit/` (organisers' generator + 2 checkers, paths fixed for the new folder) + `seed_proof.py`: seeds 7 and 42 plus a renamed-ID copy of seed 7, every scenario replayed, A–H walked through the API; result in `docs/evidence/raw/seed-proof-20261205.md`; `make seed-proof`. No hard-coded record ID, SHA, author or pod name found in app code |
| 1 datasets | done | contract C2: `GET /datasets`, `POST /datasets/generate`, `POST /datasets/upload` (multipart `file`, field errors), `DELETE /datasets/{id}`, `GET /scenarios?dataset=`, `POST /runs` with `dataset` (kept on the run); sets under `data/datasets/` (git-ignored); tests in `tests/unit/telemetry/test_datasets_api.py` |
| 2 custom incident (C3) | done | `POST /datasets/custom` builds one compact fixture from the form (topology from the bundled data, signals from the mechanism catalogue) and stores it like an upload; `GET /datasets/custom/problems` lists the allowed `problem` values; `other` ends in NEEDS_REVIEW, an injection in the change message is flagged; 6 more tests |

