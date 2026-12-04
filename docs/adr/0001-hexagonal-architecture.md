# ADR-0001 — Hexagonal (ports and adapters) architecture

- **Status:** accepted
- **Date:** 2026-12-04
- **Author:** Ariful (task A10); applies to the whole team
- **Statement:** Part II, Section 19 (mandatory architecture)

## Context

Three people build one platform in 24 hours, in parallel, with an AI assistant each. The statement requires
the same analysis to run on fixture data and on a live telemetry stack, a remediation path that can be a
simulated cluster or a Git pull request, a reasoning step that can be a cloud model, a local model, rules,
or a fault injector — and the ability to **swap an adapter live by configuration** in front of the judges.
It also asks for an architecture test, contract tests per port, and at least two adapters per port.

Without a firm boundary, framework code (FastAPI, SQLAlchemy, LLM SDKs, HTTP clients) leaks into the
decision logic; then swapping an adapter means editing the logic, tests need a database, and three people
edit the same files.

## Decision

1. **Four layers, one dependency direction:** `domain` ← `application` ← `adapters` ← `entrypoints`.
   - `domain/`: plain frozen dataclasses and pure functions; **standard library only**.
   - `application/`: use cases and the **ports** (Python `Protocol`s); imports only `domain`.
   - `adapters/`: implementations of the ports (fixture and live telemetry, SQL persistence, reasoning,
     remediation, observability). May use any library.
   - `entrypoints/`: FastAPI app, worker process, and the composition root (`wiring/`).
2. **Enforced, not hoped for:** `backend/importlinter.ini` forbids `domain` and `application` from importing
   FastAPI, Starlette, Pydantic, SQLAlchemy, psycopg, httpx, requests, LangGraph, google-genai,
   OpenTelemetry, prometheus-client, YAML, Git or the adapters/entrypoints packages. `make test` runs it; CI
   fails on a violation.
3. **Composition root with lazy factories** (`entrypoints/wiring`): each owner registers their adapters in
   their own module (`analysis.py`, `decision.py`, `ops.py`, `telemetry_live.py`); which adapter answers a
   port is decided by `config/*.yaml`.
4. **Auto-discovery instead of shared edits:** API routers, worker loops, SQLAlchemy model modules and wiring
   modules are discovered by package scan, so adding a feature means adding a file in one's own folder.
5. **Every port ships an in-memory fake first,** so others build against it before the real adapter exists.

## Ports and their adapters

| Port | Adapters | Selected by |
|---|---|---|
| MetricsQuery / LogQuery / TraceQuery | fixture store (memory, SQL) · Prometheus / Loki / Tempo · failover of the two | `platform.yaml → telemetry.mode` |
| ChangeEventQuery | fixture (git, gitops, k8s_audit, feature_flag) | `platform.yaml → changes.source` |
| Remediation | simulated cluster · Git pull request | `platform.yaml → remediation.adapter` |
| Reasoning | Gemini 3.8 Live · rules · fault (scenario R) | `agent.yaml → reasoning.adapter` |
| EventStore / UnitOfWork / Outbox / Idempotency | PostgreSQL · in-memory | `DATABASE_URL` |
| SelfTelemetry | no-op · Prometheus · OpenTelemetry | `OTEL_EXPORTER_OTLP_ENDPOINT` |
| Clock | replay clock · system clock · fixed clock (tests) | per run |

## Consequences

- **Good:** the same use case runs on fixtures in a unit test, on PostgreSQL in integration tests, and on the
  live stack in a demo; an adapter swap is one config line and a restart; three people rarely touch the same
  file; the architecture test makes the rule visible to every AI assistant.
- **Costs:** more files and indirection than a single FastAPI app; DTOs are mapped at the boundary;
  framework-level features (middleware, startup hooks) need a small discovery hook in the app factory.
- **Follow-ups:** ADR-0002 (SLI exclusions and window assumptions, Yeaser), ADR-0003 (GitOps-native
  remediation, Ragib), ADR-0004 (guardrails outside the model, Ragib), ADR-0005 (event sourcing, outbox,
  idempotency, Ragib).
