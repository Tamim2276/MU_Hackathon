/**
 * A6 data layer: agent runs and trajectories, autonomy and kill switch, guardrail feeds, and Learn
 * (calibration, corrections, post-incident review). Endpoints and shapes are BUILD_PLAN 6.1 / 6.5;
 * Ragib (R7, R8) and Yeaser (Y10) serve them. In mock mode the files in src/mocks answer.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, apiFetch } from "@/api/client";
import { isMockMode } from "@/api/config";
import { useRole } from "@/components/RoleProvider";
import autonomyMock from "@/mocks/agent-autonomy.json";
import runsMock from "@/mocks/agent-runs.json";
import trajectoryMock from "@/mocks/agent-trajectory.json";
import calibrationMock from "@/mocks/calibration.json";
import correctionsMock from "@/mocks/corrections.json";
import injectionsMock from "@/mocks/guardrail-injections.json";
import violationsMock from "@/mocks/guardrail-violations.json";
import reviewMock from "@/mocks/review.json";

export type AutonomyLevel = "L0" | "L1" | "L2" | "L3";
export const AUTONOMY_LEVELS: AutonomyLevel[] = ["L0", "L1", "L2", "L3"];

export type AgentRun = {
  id: string;
  incident_id: string;
  runtime: string;
  reasoning_adapter?: string;
  model?: string | null;
  autonomy_level?: string | null;
  status: string;
  started_at?: string | null;
  ended_at?: string | null;
  steps: number;
  tool_calls: number;
  tokens_in: number;
  tokens_out: number;
  wall_ms: number;
  stop_reason?: string | null;
};

export type GuardrailDecision = {
  layer: string;
  guard: string;
  verdict: "allow" | "reject" | "flag";
  reason: string;
};

export type TrajectoryStep = {
  step_no: number;
  agent: string;
  node: string;
  tool: string | null;
  arguments: Record<string, unknown>;
  model: string | null;
  fallback_from: string | null;
  input_digest: string;
  reasoning_summary: string;
  result_summary: string;
  result_refs: string[];
  guardrails: GuardrailDecision[];
  duration_ms: number;
  tokens_in: number;
  tokens_out: number;
};

export type RouteDecision = {
  step_no: number;
  situation: string;
  suggested: string | null;
  chosen: string;
  allowed: boolean;
  reason: string;
};

export type Budget = {
  max_agent_steps: number;
  max_tool_calls: number;
  max_tokens: number;
  max_wall_clock_seconds: number;
};

export type Trajectory = {
  run: AgentRun & {
    budget?: Budget;
    question?: {
      id: string;
      question: string;
      asked_at: string;
      answer: string | null;
    } | null;
  };
  steps: TrajectoryStep[];
  route_decisions: RouteDecision[];
};

export type Autonomy = {
  default: AutonomyLevel;
  per_action: Record<string, AutonomyLevel>;
  kill_switch: boolean;
};

export type GuardrailViolation = {
  id: number;
  agent_run_id: string | null;
  incident_id: string | null;
  layer: string;
  guard: string;
  detail: string;
  raw_excerpt: string | null;
  created_at: string;
};

export type InjectionFlag = {
  id: number;
  run_id: string;
  incident_id: string | null;
  source_kind: string;
  source_ref: string;
  excerpt: string;
  patterns: string[];
  created_at: string;
};

export type Calibration = {
  attributions: number;
  attribution_precision: number | null;
  abstentions: number;
  correct_abstention_rate: number | null;
  evidence_links: number;
  evidence_path_validity: number | null;
  truth_sources?: Record<string, number>;
  computed_at?: string;
};

export type Correction = {
  id: string;
  incident_id: string;
  target_kind: string;
  before: unknown;
  after: unknown;
  pattern: string | null;
  actor: string;
  role: string;
  rationale: string;
  active: boolean;
  created_at: string;
  reused_in?: string[];
};

export type Review = {
  incident_id: string;
  markdown: string;
  generated_by: string;
  created_at: string;
};

/** True when the API does not serve this endpoint yet (404 / 405): the UI says so instead of failing. */
export function notServed(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 404 || err.status === 405);
}

function useA6Get<T>(path: string | null, mock: unknown, refetchMs?: number) {
  const { role } = useRole();
  return useQuery({
    queryKey: [path, role],
    enabled: path !== null,
    refetchInterval: refetchMs,
    queryFn: async () =>
      isMockMode()
        ? (structuredClone(mock) as T)
        : apiFetch<T>(path as string, { role }),
  });
}

export const useAgentRuns = (incidentId?: string) =>
  useA6Get<AgentRun[]>(
    incidentId
      ? `/agent/runs?incident_id=${encodeURIComponent(incidentId)}`
      : "/agent/runs",
    runsMock,
    3000,
  );

export const useTrajectory = (runId: string | null) =>
  useA6Get<Trajectory>(
    runId ? `/agent/runs/${encodeURIComponent(runId)}/trajectory` : null,
    trajectoryMock,
    3000,
  );

export const useAutonomy = () =>
  useA6Get<Autonomy>("/agent/autonomy", autonomyMock, 5000);
export const useViolations = () =>
  useA6Get<GuardrailViolation[]>(
    "/guardrails/violations",
    violationsMock,
    5000,
  );
export const useInjections = () =>
  useA6Get<InjectionFlag[]>("/guardrails/injections", injectionsMock, 5000);
export const useCalibration = () =>
  useA6Get<Calibration>("/calibration", calibrationMock);
export const useCorrections = () =>
  useA6Get<Correction[]>("/corrections", correctionsMock);
export const useReview = (incidentId: string | null) =>
  useA6Get<Review>(
    incidentId ? `/incidents/${encodeURIComponent(incidentId)}/review` : null,
    reviewMock,
  );

function useA6Mutation<B>(method: "POST" | "PUT", path: string) {
  const { role } = useRole();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: B) => apiFetch<unknown>(path, { role, method, body }),
    onSuccess: () => client.invalidateQueries(),
  });
}

/** POST /agent/kill-switch {on, reason} — every incident drops to L0 within one agent step (R15). */
export const useKillSwitch = () =>
  useA6Mutation<{ on: boolean; reason: string }>("POST", "/agent/kill-switch");
/** PUT /agent/autonomy — default and per-action autonomy levels. */
export const useSetAutonomy = () =>
  useA6Mutation<{
    default: AutonomyLevel;
    per_action: Record<string, AutonomyLevel>;
    reason: string;
  }>("PUT", "/agent/autonomy");
export const useTakeOver = (runId: string) =>
  useA6Mutation<{ reason: string }>(
    "POST",
    `/agent/runs/${encodeURIComponent(runId)}/takeover`,
  );
export const useAnswerQuestion = (incidentId: string, questionId: string) =>
  useA6Mutation<{ answer: string }>(
    "POST",
    `/incidents/${encodeURIComponent(incidentId)}/questions/${encodeURIComponent(questionId)}/answer`,
  );
export const useGenerateReview = (incidentId: string) =>
  useA6Mutation<Record<string, never>>(
    "POST",
    `/incidents/${encodeURIComponent(incidentId)}/review`,
  );
