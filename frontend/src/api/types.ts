/**
 * API types the UI needs now, written from BUILD_PLAN 6.5. Replaced by types generated from
 * /openapi.json (openapi-typescript) once the backend routers exist.
 */

/** Error body for every non-2xx response (BUILD_PLAN 6.3 / statement §12). */
export type ErrorBody = { error: string; message: string; detail: string };

export type BreakerState = "closed" | "open" | "half_open" | "n/a";

/** GET /system/status (health.py). Fields beyond id/version arrive as A7/A8 land, so they are optional. */
export type SystemStatus = {
  instance_id: string;
  app_version: string;
  event_store_writable?: boolean | null;
  read_only?: boolean | null;
  read_only_reason?: string | null;
  outbox?: { depth: number; oldest_age_s: number | null } | null;
  kill_switch?: boolean;
  autonomy_default?: string | null;
  worker_heartbeat_age_s?: number | null;
  instances?: { id: string; version: string; ready: boolean }[];
  database?: string;
  worker?: { heartbeat_age_s: number | null; healthy: boolean | null };
  telemetry?: {
    mode: string;
    path_in_use: string;
    last_failover_at: string | null;
  };
  ai?: { chain: { adapter: string; breaker: BreakerState }[] };
  monitored_service?: Record<string, string>;
  self_slo?: {
    window_minutes: number;
    requests: number;
    errors: number;
    availability: number | null;
    p95_ms: number | null;
    objective: number;
    p95_target_ms: number;
    met: boolean | null;
  };
  alerts?: AlertState[];
  ops_error?: string;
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
  /** "ok" = never fired. */
  state: "firing" | "resolved" | "ok";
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
export type Reading = "corrected" | "part1" | "advanced" | "variant";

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
  /** Contract C2: bundled | seed-<n> | upload-<id>; missing means bundled. */
  dataset?: string;
};

/** GET /slo (Yeaser) — mirrors config/slo.yaml. */
export type Assumption = "sustained" | "clean_prior" | "require_data";

export type SloConfigView = {
  config_version: number;
  long_window_assumption: Assumption;
  services: {
    service: string;
    objective: number;
    window_days: number;
    budgeting_method: string;
  }[];
  exclusions: {
    id: string;
    enabled: boolean;
    match: Record<string, unknown>;
  }[];
  burn_rate_ladder: {
    tier: number;
    long: string;
    short: string;
    factor: number;
    action: "page" | "ticket";
  }[];
};

/** PATCH /slo/{service} body: only the fields that change, plus a required reason (R1, versioned). */
export type SloPatch = {
  objective?: number;
  window_days?: number;
  long_window_assumption?: Assumption;
  exclusions?: Record<string, boolean>;
  reason: string;
};

/** IndicatorSnapshot fields the UI reads (BUILD_PLAN 6.5). */
export type TierResult = {
  tier: number;
  long: string;
  short: string;
  factor: number;
  long_burn: number | null;
  short_burn: number | null;
  fired: boolean;
  action: string;
  note?: string;
  /** Same tier under the other long-window reading (clean prior), when data is shorter than the window. */
  long_clean_prior?: number | null;
  short_clean_prior?: number | null;
};

export type ExclusionResult = {
  rule_id: string;
  enabled: boolean;
  removed: number;
  sli_without: number | null;
  error_rate_without: number | null;
  description?: string;
};

export type IndicatorSnapshot = {
  id: number;
  run_id: string;
  service: string;
  config_version: number;
  objective: number;
  sli: number | null;
  error_rate: number | null;
  totals: { seen: number; user_visible: number; user_visible_errors: number };
  single_window_burn: { window: string | null; burn: number | null };
  tiers: TierResult[];
  /** Fields below are in every real snapshot (Yeaser, observe.py); optional so older mocks still type-check. */
  kind?: string;
  subject?: string | null;
  as_of?: string;
  path?: string;
  exclusions?: ExclusionResult[];
  assumption?: {
    mode: string;
    data_minutes: number;
    alternative: { mode: string; long_burns: Record<string, number | null> };
    note: string;
  };
  budget?: {
    allowed_failures: number;
    consumed: number;
    consumed_pct: number;
    remaining_pct: number;
  } | null;
  other_path?: {
    path: string;
    sli: number | null;
    agrees: boolean | null;
    note?: string;
  };
  decision?: {
    page: boolean;
    fired_tiers: number[];
    severity_hint: string | null;
    reason: string;
  };
  no_data?: boolean;
  gaps?: string[];
};

/** Incident lifecycle (BUILD_PLAN 4.14) and severity labels (4.10). */
export const INCIDENT_STATUSES = [
  "DETECTED",
  "ATTRIBUTING",
  "ATTRIBUTED",
  "NEEDS_REVIEW",
  "PLANNING",
  "AWAITING_APPROVAL",
  "EXECUTING",
  "VERIFYING",
  "RESOLVED",
  "ESCALATED",
] as const;
export type IncidentStatus = (typeof INCIDENT_STATUSES)[number];

export const SEVERITIES = ["SEV-1", "SEV-2", "SEV-3", "UNATTRIBUTED"] as const;
export type Severity = (typeof SEVERITIES)[number];

/** GET /incidents row (Ragib, schemas/incidents.py → incident_summary). */
export type IncidentSummary = {
  id: string;
  run_id: string;
  service: string;
  summary: string;
  status: IncidentStatus;
  severity: Severity | null;
  opened_at: string | null;
  updated_at: string | null;
};

/** Filters of GET /incidents; empty string = no filter. */
export type IncidentFilters = {
  status: string;
  severity: string;
  service: string;
  run_id: string;
};

/** GET /incidents/{id} (Ragib, schemas/incidents.py → incident_detail). Cause and impact come from
 *  GET /evidence?incident_id= and the impact_assessed history event, not from this body. */
export type IncidentDetail = {
  id: string;
  run_id: string;
  service: string;
  group_key: string;
  summary: string;
  status: IncidentStatus;
  severity: Severity | null;
  severity_reason: string | null;
  processing: {
    state: string | null;
    ai_status: "ok" | "degraded" | "unavailable" | null;
    answered_by: string | null;
    fallback_from: string | null;
  };
  autonomy_level: string | null;
  attribution: { id: string } | null;
  plan: { id: string } | null;
  escalation_reasons: string[];
  reopen_count: number;
  budget: { consumed: number | null; remaining: number | null };
  version: number;
  opened_at: string | null;
  updated_at: string | null;
  closed_at: string | null;
};

/** One evidence item of an attribution (Yeaser, domain/attribution/evidence.py). */
export type EvidenceItem = {
  kind: "metric" | "log" | "span" | "change" | "query";
  ref: string | null;
  label: string;
  query: string;
  role: "supports" | "rules_out" | "gap";
  value?: number | null;
  about?: string | null;
};

export type FieldChange = {
  field: string;
  previous: string | null;
  current: string | null;
};

export type RuledOut = {
  candidate: string;
  reason: string;
  evidence_refs: string[];
};

/** GET /evidence?incident_id= and GET /attributions/{id} (Yeaser, Attribution dataclass as JSON). */
export type Attribution = {
  id: string | null;
  incident_id: string;
  run_id: string;
  status: "proposed" | "confirmed" | "corrected" | "declined";
  decision: "ATTRIBUTED" | "NEEDS_REVIEW" | "UNATTRIBUTED";
  cause_kind: "change" | "pod" | "dependency" | "none";
  object_kind: string | null;
  object_name: string | null;
  changes: FieldChange[];
  change_ref: string | null;
  change_refs: string[];
  failure_mode: string;
  mechanism: string | null;
  support: "supported" | "correlated" | "insufficient";
  evidence: EvidenceItem[];
  ruled_out: RuledOut[];
  missing: string[];
  sources_searched: string[];
  reason: string;
  narrative: string;
  unresolved: string[];
  produced_by: string;
  influenced_by: string[];
  intent: Record<string, unknown>;
  owner: Record<string, unknown>;
  alternatives: Record<string, unknown>[];
  notes: string[];
  /** Evidence refs whose text tried to instruct the AI (scenario Q) — shown, never followed. */
  injections: string[];
  as_of: string | null;
  service: string | null;
  /** What the planner should do for this cause (Yeaser): POST /plans with {} uses it. */
  plan_request?: {
    mechanism: string;
    target: string;
    target_service?: string | null;
    changes?: {
      field: string;
      previous: string | null;
      current: string | null;
    }[];
  } | null;
};

export type Principal = { id: string; kind: string };

/** A change event as returned inside GET /evidence/{run_id}/{ref} (`message` is untrusted text). */
export type ChangeEvent = {
  ref: string;
  source: string;
  at: string;
  repo: string | null;
  path: string | null;
  object_kind: string | null;
  object_name: string | null;
  field: string | null;
  previous: string | null;
  current: string | null;
  sha: string | null;
  author: Principal | null;
  merged_by: Principal | null;
  signed: boolean | null;
  squash: boolean | null;
  message: string | null;
  is_emergency: boolean | null;
  change_record: string | null;
  committed_at: string | null;
  merged_at: string | null;
  synced_at: string | null;
};

/** GET /evidence/{run_id}/{ref}: one item, the query that finds it and who cites it. */
export type EvidenceLookup<T = Record<string, unknown>> = {
  run_id: string;
  ref: string;
  kind: "metric" | "log" | "span" | "change" | "request";
  item: T;
  query: string;
  cited_by: {
    attribution_id: string | null;
    incident_id: string | null;
    role: string | null;
    label: string | null;
  }[];
  untrusted_fields?: string[];
};

/** POST /incidents/{id}/attribution body (Ragib, schemas/attribution.py). */
export type AttributionDecisionBody = {
  decision: "confirm" | "correct" | "decline";
  note?: string;
  rationale?: string;
  reason?: string;
  missing?: string[];
  corrected?: {
    id: string;
    object_name: string;
    changes: { field: string; previous: string; current: string }[];
    ruled_out?: RuledOut[];
  };
};

/** GET /history/{id} entry (Ragib, schemas/history.py). `payload` carries event details. */
export type HistoryEntry = {
  id: number;
  stream_id: string;
  seq: number;
  event_type: string;
  at: string;
  actor: string;
  role: string | null;
  record_id?: string | null;
  note: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  payload?: Record<string, unknown>;
};

/** Impact as recorded in the impact_assessed event (Yeaser, domain/impact/impact.py). */
export type BlastRadius = {
  services: string[];
  routes: string[];
  pods: string[];
  merchants: string[];
  callers: string[];
  /** Failing services users never reach: reported, not counted in the radius. */
  off_edge: string[];
};

export type Amplification = {
  rq_total: number | null;
  rq_retry: number | null;
  part1_factor: number | null;
  failed_attempt_rate: number | null;
  attempts_per_failed_request: number | null;
  load_amplification: number | null;
  method: string;
};

export type Impact = {
  user_visible_requests: number;
  user_visible_errors: number;
  user_visible_rate: number | null;
  internal_rate: number | null;
  attempts: number;
  failed_attempts: number;
  amplification: Amplification;
  radius: BlastRadius;
  counters: string[];
  excluded: Record<string, number>;
};

/** The latest assessment pulled out of the history: level, reason, impact, when, by whom. */
export type ImpactAssessment = {
  level: string | null;
  reason: string;
  impact: Impact;
  at: string;
  actor: string;
};

/** PATCH /incidents/{id} to change severity (needs a reason, permission change_severity). */
export type SeverityPatch = { severity: string; reason: string };

/** Safety chain verdict of one guard (Ragib, BUILD_PLAN 4.11). */
export type Verdict = {
  guard: string;
  outcome: "pass" | "hold" | "refuse";
  reason: string;
};

/** One planned action (Ragib, schemas/plans.py → action_out). */
export type PlannedAction = {
  id: string;
  order: number;
  type: string;
  ladder_level: string | null;
  target: string;
  params: Record<string, unknown>;
  args_hash: string;
  idempotency_class: string;
  reversible: boolean | string;
  reversibility: string;
  blast_radius: string;
  required_autonomy: string | null;
  out_of_band: boolean;
  verdicts: Verdict[];
  decision: "allow" | "hold" | "refuse";
  status: string;
};

/** GET /incidents/{id}/plans item (schemas/plans.py → plan_out). */
export type Plan = {
  id: string;
  incident_id: string;
  version: number;
  status: string;
  created_by: string;
  created_at: string | null;
  rationale: string | null;
  edited_from: string | null;
  approval_requested_at: string | null;
  actions: PlannedAction[];
};

/** POST /incidents/{id}/plans body. */
export type PlanCreateBody = {
  mechanism: string;
  target: string;
  target_service?: string | null;
  changes: { field: string; previous: string; current: string }[];
  remediation_adapter: "simulated_cluster" | "git_pr";
  missing?: string[];
};

/** POST /incidents/{id}/approvals body: the exact action and its arguments hash. */
export type ApprovalBody = {
  plan_id: string;
  action_id: string | null;
  decision: "approved" | "rejected" | "escalated";
  args_hash: string;
  rationale: string;
};

/** POST /incidents/{id}/actions response: 202 first time, 200 + the same body on replay. */
export type ExecuteResponse = {
  execution_id: string;
  action_id: string;
  status: string;
  idempotency_key: string;
};

/** GET /incidents/{id}/executions item. */
export type Execution = {
  id: string;
  action_id: string;
  idempotency_key: string;
  status: string;
  actor: string;
  adapter: string;
  before_value: unknown;
  after_value: unknown;
  error: string | null;
  queued_at: string | null;
  applied_at: string | null;
};

/** GET /alerts (A8): definitions with current state, and recent episodes with fire/clear evidence. */
export type AlertDetail = AlertState & {
  condition: string;
  window_seconds: number;
  recovery_condition: string;
  recovery_seconds: number;
};

export type AlertEpisode = {
  id: number;
  name: string;
  state: "firing" | "resolved";
  fired_at: string;
  cleared_at: string | null;
  last_true_at: string;
  evidence: Record<string, unknown>;
  condition: string;
  window_seconds: number;
  recovery_condition: string;
};

export type AlertsResponse = {
  alerts: AlertDetail[];
  episodes: AlertEpisode[];
  unavailable?: string;
};
