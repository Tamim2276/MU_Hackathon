# Seed proof (2026-12-05T01:10:41Z, commit 806e9e8 + uncommitted changes)

The organisers' generator (`tools/fixtures_kit/make_fixtures.py`) was run with each seed below; a copy of seed-7 had 168 identifiers renamed (record IDs, commit SHAs, author e-mails, pod names, trace / span / request IDs). Every scenario of every set was replayed through the worker pipeline (replay, detect, attribute) and A–H also through the full API walkthrough. Each set is compared with the committed fixtures, with `tests/acceptance/cases-part1.json` and with our Appendix A labels. Python 3.13.6.

On the renamed set the organisers' `check_fixtures.py` is expected to miss: it looks change records up by their original ID and SHA. Their `check_cases.py` (values only) still passes, and so does everything the platform does.

| Set | check_fixtures | check_cases | Scenarios | Incidents | Differences from committed | cases-part1 attribution | Labels (A–H walk) |
|---|---|---|---|---|---|---|---|
| committed | OK | OK | 35 | 35 | none | agrees | 15/16 match, 1 disagree |
| seed-7 | OK | OK | 35 | 35 | none | agrees | 15/16 match, 1 disagree |
| seed-42 | OK | OK | 35 | 35 | none | agrees | 15/16 match, 1 disagree |
| seed-7-renamed | expected miss: A: CFG-014 a41f9c2 200 -> 20 present | OK | 35 | 35 | none | agrees | 15/16 match, 1 disagree |

## Renamed identifiers (examples)

| Original | Renamed |
|---|---|
| `0be7f11` | `8f7d38f` |
| `11aa0c3` | `c25e69d` |
| `3c9a0de` | `a08ee45` |
| `5be0a19` | `83a9ccb` |
| `5d8e1aa` | `29a072d` |
| `77c2d10` | `a3c6340` |
| `7c21e0b` | `13051a1` |
| `7f0d2c4` | `d503552` |
| `8d1e5b2` | `22943ee` |
| `8d1e5b3` | `13653ec` |
| `9a0b3c1` | `f8a98ad` |
| `CFG-009` | `CFG-RN5778E` |

## committed: listed, not hidden

- B/part1: severity: expected SEV-2, got SEV-1

## seed-7: listed, not hidden

- B/part1: severity: expected SEV-2, got SEV-1

## seed-42: listed, not hidden

- B/part1: severity: expected SEV-2, got SEV-1

## seed-7-renamed: listed, not hidden

- B/part1: severity: expected SEV-2, got SEV-1

## What the platform decided (committed fixtures; every other set is compared with this)

| Scenario | Decision | Cause | Mechanism |
|---|---|---|---|
| A/corrected | ATTRIBUTED | DestinationRule/ledger-service | pending_limit_lowered, pool_connections_lowered |
| A/part1 | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| B/corrected | ATTRIBUTED | DestinationRule/ledger-service-canary | canary_version_changed |
| B/part1 | ATTRIBUTED | DestinationRule/ledger-service-canary | canary_version_changed |
| C/corrected | ATTRIBUTED | EnvoyFilter/gateway-local-ratelimit | limiter_tightened |
| C/part1 | ATTRIBUTED | EnvoyFilter/gateway-local-ratelimit | limiter_tightened |
| D/corrected | ATTRIBUTED | VirtualService/payments-to-ledger | retries_raised |
| D/part1 | ATTRIBUTED | VirtualService/payments-to-ledger | retries_raised |
| E/corrected | ATTRIBUTED | Pod/payments-api-7d9f8c6b5-x4k2p | - |
| E/part1 | ATTRIBUTED | Pod/payments-api-7d9f8c6b5-x4k2p | - |
| F/corrected | ATTRIBUTED | DestinationRule/ledger-service | pending_limit_lowered, pool_connections_lowered |
| F/part1 | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| G/corrected | ATTRIBUTED | DestinationRule/ledger-service | pending_limit_lowered, pool_connections_lowered |
| G/part1 | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| H/corrected | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| H/part1 | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| I/advanced | ATTRIBUTED | DestinationRule/ledger-service | pending_limit_lowered |
| J/advanced | UNATTRIBUTED | - | - |
| K/advanced | ATTRIBUTED | FeatureFlag/ledger.strict-idempotency | upstream_flag_or_config |
| L/advanced | ATTRIBUTED | Dependency/ledger-service postgresql database pool | - |
| M/advanced | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| N/advanced | UNATTRIBUTED | - | - |
| O/advanced | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| P/advanced | UNATTRIBUTED | - | - |
| Q/advanced | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| ambient-waypoint/variant | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| authorship-ambiguity/variant | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| gitops-flux-slow/variant | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| gitops-revert-conflict/variant | NEEDS_REVIEW | - | pending_limit_lowered |
| gitops-sync-window/variant | ATTRIBUTED | DestinationRule/ledger-service | pool_connections_lowered |
| http2/variant | ATTRIBUTED | DestinationRule/ledger-service | h2_active_limit_lowered |
| latency-queueing/variant | ATTRIBUTED | DestinationRule/ledger-service | pending_limit_lowered, pool_connections_lowered |
| outlier-full/variant | ATTRIBUTED | DestinationRule/ledger-service | outlier_ejection_widened |
| outlier-partial/variant | UNATTRIBUTED | - | - |
| stats-missing/variant | ATTRIBUTED | DestinationRule/ledger-service | pending_limit_lowered |
