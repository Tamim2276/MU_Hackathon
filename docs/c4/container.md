# C4 level 2 — Containers

The processes of one installation and how they talk. In development each runs on the host
(`make api`, `make worker`, `make fe`, `make db-up`); the observability stack runs in Docker.

```mermaid
flowchart TB
  browser["Browser<br/>operator console"]

  subgraph app["CHA-BAGAN OPS AI"]
    ui["UI — Next.js :3000<br/>forwards /api to the API"]
    api["API — FastAPI :8000<br/>stateless; /healthz /readyz /metrics<br/>evaluates the dead-man's switch"]
    worker["Worker — Python loops<br/>replay ticker · detector · attribution · dispatcher<br/>controller sim · verifier · heartbeat · alerts"]
    db[("PostgreSQL 16<br/>telemetry store · event store · projections<br/>outbox · idempotency keys · alerts · heartbeats")]
  end

  subgraph obs["Observability stack (Docker, stack/)"]
    col["OTel Collector :4317/:4318<br/>otlp + prometheus receivers"]
    prom[("Prometheus :9090")]
    loki[("Loki :3100")]
    tempo[("Tempo :3200")]
    graf["Grafana :3001"]
  end

  gemini["Gemini 3.8 Live (cloud)"]
  exporter["fixture exporter :9464<br/>replay_live.py (OTLP)"]

  browser --> ui
  ui -->|"/api → HTTP JSON, X-Role / X-Actor"| api
  api --> db
  worker --> db
  worker -->|"reasoning (breaker → rules)"| gemini
  api -.->|"live queries, 5/s cap, failover to the store"| prom & loki & tempo
  worker -.->|"live queries, 5/s cap, failover to the store"| prom & loki & tempo
  col -->|"scrapes /metrics"| api
  exporter --> col
  col --> prom & loki & tempo
  graf --> prom & loki & tempo
```

| Container | Owner | Notes |
|---|---|---|
| UI | Ariful | role switcher; READ-ONLY and telemetry-backup banners; never renders untrusted text as HTML |
| API | Ragib (app), routers by owner | auto-discovered routers; every response carries `X-Request-Id`, `X-Instance-Id`, `X-App-Version` |
| Worker | Ragib (main), loops by owner | each loop isolated: one failing loop never stops the others |
| PostgreSQL | Yeaser (base), tables by owner | volume `pgdata` survives restarts |
| Observability stack | Ariful | organiser stack + `prometheus` receiver; optional for fixture runs |

Planned (A7): two API instances behind nginx with readiness checks, and the worker as its own container.
