# C4 level 1 — System context

Who uses CHA-BAGAN OPS AI and what it talks to. Everything on the right is simulated or replayed in this
build (fixtures, a simulated cluster, a local Git repository, simulated GitOps controllers).

```mermaid
flowchart LR
  sre["SRE on call<br/>(approves, closes)"]
  pe["Platform engineer<br/>(SLO config, releases)"]
  so["Service owner<br/>(confirms the cause)"]
  em["Engineering manager<br/>(severity, kill switch)"]

  subgraph platform["CHA-BAGAN OPS AI"]
    core["Observe → Detect → Attribute → Impact<br/>→ Decide → Act → Verify → Record"]
  end

  tel["Mesh telemetry<br/>fixtures A–R · or OTel Collector →<br/>Prometheus / Loki / Tempo"]
  chg["Change sources<br/>Git · GitOps · k8s audit · feature flags"]
  cluster["Simulated cluster + GitOps controllers<br/>(Argo CD self-heal, Flux)"]
  git["Git desired state<br/>(revert pull requests)"]
  llm["Gemini 3.8 Live<br/>(primary model, audio transcript)"]

  sre & pe & so & em -->|"operator console (browser)"| platform
  tel -->|"metrics, logs, spans"| platform
  chg -->|"change events"| platform
  platform -->|"approved, idempotent actions"| cluster
  platform -->|"field-level revert PR"| git
  platform <-->|"classify, judge intent, narrate"| llm
  cluster -. "self-heal reverts, sync" .-> platform
```

Plain words: the platform reads what the mesh did and what changed, decides with rules plus AI, asks a named
human when it must, acts through the remediation port, verifies, and records every step.
