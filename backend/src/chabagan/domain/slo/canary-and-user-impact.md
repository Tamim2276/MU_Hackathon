# Canary and real user impact: how we tell

Example: **scenario B (corrected)**. 30,000 requests, 4,260 failed (14.2%).
Is it a real outage? No. Here is how we know.

---

## 1. Which version is the canary?

The canary is set in the config, not guessed.

**The change (commit `c0ffe42`, by `ci-bot`):**

```
object:  DestinationRule/ledger-service-canary
field:   subsets[canary].labels.version
change:  v41 -> v42
```

This means: **the canary is now `v42` of ledger-service.**

**Is the canary live?** Check its traffic weight:

| Where | Value |
|---|---|
| Context: `active_canary_routes` | `VirtualService/payments-to-ledger`, subset `canary`, weight **14.14%** |
| Metric: `rollout_canary_weight_percent` | **14.14** |

Weight above 0 means real users are being sent to the canary.

> The commit message says "13.6%". We trust the measured **14.14%**, not the message.

---

## 2. Which requests went to the canary?

Every request, metric, span and log says which side it hit:

| Source | Canary marker |
|---|---|
| Request row | `is_canary: true` |
| Metric | `http_requests_total{rollout="canary"}` |
| Span | `subset: "canary"` / `rollout: "canary"` |
| Log | `"subset":"canary"` |

---

## 3. Split the numbers

| Group | Requests | Failed | Error rate |
|---|---|---|---|
| Stable | 25,758 | 18 | **0.07%** (normal) |
| Canary | 4,242 | 4,242 | **100%** |
| All | 30,000 | 4,260 | 14.2% (misleading) |

**Answer:** the canary `v42` is broken. The stable service is healthy.
Severity **SEV-2** (subset only), **no page**.

---

## 4. Is it a real user problem? Ask 4 questions

A request counts as a **real user failure** only if all four are true:

| # | Question | Field | Excluded when |
|---|---|---|---|
| 1 | Did it go to the stable service? | `is_canary` | `true`: counted on its own as the canary subset |
| 2 | Is it the user's own request, not a retry? | `attempt_number` | `> 1`: internal retry |
| 3 | Did the app fail, not the rate limiter? | `mesh_rejected`, HTTP 429 | `true`: reported as **shed rate** |
| 4 | Is the service on the user path? | `edge_path` in context | `false`: no user impact (e.g. `settlement-service`) |

These rules live in `config/slo.yaml` (`exclusions:`), so they can be switched off and recomputed.

> Canary users are real people too. That is why a broken canary is still **SEV-2**, not ignored.

---

## 5. What kind of failure? (`response_flags`)

| Flag | Means | Example |
|---|---|---|
| `UO` | Connection limit hit | A: `maxConnections` 200 → 20 |
| `RL` + 429 | Rate limiter dropped it | C: `tokens_per_fill` 150 → 70 |
| `URX` | Retries ran out | D: retries 0 → 2 |
| `UC` | One pod crashing | E: one bad pod |
| `-` | The app itself returned the error | B: canary `v42` |

---

## 6. Metrics to watch

| Metric | Tells you |
|---|---|
| `http_requests_total`, `http_requests_errors_total` (`source="gateway-edge"`) | What users saw |
| same, by `rollout="canary"` / `"stable"` | Canary vs stable |
| `rollout_canary_weight_percent` | How much traffic the canary gets |
| `envoy_cluster_upstream_rq_pending_overflow`, `envoy_cluster_upstream_cx_overflow` | Connection limit problems (A) |
| `envoy_cluster_upstream_rq_retry`, `envoy_cluster_upstream_rq_total` | Retry amplification (D) |
| `envoy_http_local_rate_limited` | Rate limiter drops (C) |
| `kube_pod_status_ready`, `kube_pod_container_status_restarts_total` | Pod health (E) |

---

## In one line

**Split by `rollout` → if only the canary fails, blame the canary version from the commit.
Then apply the 4 questions → what is left is the real user error rate.**
