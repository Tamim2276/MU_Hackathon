/**
 * API types the UI needs now, written from BUILD_PLAN 6.5. Replaced by types generated from
 * /openapi.json (openapi-typescript) once the backend routers exist.
 */

/** Error body for every non-2xx response (BUILD_PLAN 6.3 / statement §12). */
export type ErrorBody = { error: string; message: string; detail: string };

export type BreakerState = "closed" | "open" | "half_open" | "n/a";

export type SystemStatus = {
  instance_id: string;
  app_version: string;
  instances: { id: string; version: string; ready: boolean }[];
  database: string;
  event_store_writable: boolean;
  read_only: boolean;
  worker: { heartbeat_age_s: number; healthy: boolean };
  outbox: { depth: number; oldest_age_s: number };
  telemetry: {
    mode: string;
    path_in_use: string;
    last_failover_at: string | null;
  };
  ai: { chain: { adapter: string; breaker: BreakerState }[] };
  kill_switch: boolean;
  monitored_service: Record<string, string>;
};

export type BurnWindow = { window: string; value: number };

export type DashboardSummary = {
  generated_at: string;
  telemetry_path: string;
  read_only: boolean;
  ai_status: "ok" | "degraded" | "unavailable";
  services: {
    service: string;
    run_id: string;
    request_rate_per_s: number;
    user_visible_error_rate: number;
    burn: { short: BurnWindow; long: BurnWindow; tier_fired: number | null };
    budget_remaining_pct: number;
    excluded: Record<string, number>;
  }[];
  incidents: Record<string, number>;
  platform: {
    worker: { healthy: boolean; heartbeat_age_s: number };
    outbox: { depth: number; oldest_age_s: number };
    actions: { succeeded: number; failed: number };
    api: { request_rate_per_s: number; p95_ms: number };
  };
  alerts: {
    name: string;
    state: "firing" | "resolved";
    fired_at: string | null;
    cleared_at: string | null;
  }[];
};
