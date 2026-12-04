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

export type BurnWindow = { window: string; value: number | null };

/** One monitored service (14B-1). Mirrors backend schemas/dashboard.py ServiceTile. */
export type ServiceTile = {
  service: string;
  run_id: string | null;
  request_rate_per_s: number | null;
  user_visible_error_rate: number | null;
  burn: { short: BurnWindow; long: BurnWindow; tier_fired: number | null };
  budget_remaining_pct: number | null;
  excluded: Record<string, number>;
};

/** Platform's own health (14B-2); null = not known yet (filled by A8). */
export type PlatformTiles = {
  worker: { healthy: boolean | null; heartbeat_age_s: number | null };
  outbox: { depth: number | null; oldest_age_s: number | null };
  actions: { succeeded: number | null; failed: number | null };
  api: { request_rate_per_s: number | null; p95_ms: number | null };
};

export type AlertState = {
  name: string;
  state: "firing" | "resolved";
  fired_at: string | null;
  cleared_at: string | null;
};

export type DashboardSummary = {
  generated_at: string;
  telemetry_path: string | null;
  read_only: boolean | null;
  ai_status: "ok" | "degraded" | "unavailable" | null;
  services: ServiceTile[];
  incidents: Record<string, number>;
  platform: PlatformTiles;
  alerts: AlertState[];
};

/** GET /scenarios (Yeaser). Shape agreed by the UI; see contract note in the A3 PR. */
export type Reading = "corrected" | "part1" | "advanced";

export type ScenarioInfo = {
  id: string;
  title: string;
  kind: "part1" | "advanced" | "variant" | "agentic";
  readings: Reading[];
  requirements: string[];
};

/** GET /runs, POST /runs (Yeaser). Columns from the runs table, BUILD_PLAN 5.2. */
export type RunStatus =
  "ingesting" | "replaying" | "tail" | "analysed" | "stopped" | "failed";

export type Run = {
  id: string;
  scenario: string;
  kind: string;
  reading: Reading;
  status: RunStatus;
  window_start: string;
  window_end: string;
  clock_at: string | null;
  speed: number;
  created_by: string;
  created_at: string;
};

export type StartRunRequest = {
  scenario: string;
  reading: Reading;
  speed: number;
};
