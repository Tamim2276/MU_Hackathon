/**
 * Agent flow graph [Ragib] (final_moment_plan C1): GET /agent/graph?incident_id=…
 * The map comes from the backend's ALLOWED_MOVES; the path is every move made on one incident
 * (by the agent, a human, or the worker). In mock mode src/mocks/agent-graph.json answers.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/api/client";
import { isMockMode } from "@/api/config";
import { useRole } from "@/components/RoleProvider";
import graphMock from "@/mocks/agent-graph.json";

export type FlowNodeKind = "start" | "hub" | "specialist" | "human" | "end";
export type FlowDirection = "forward" | "backward" | "loop" | "end";
export type MoveBy = "agent" | "human" | "worker";

export type FlowNode = {
  id: string;
  kind: FlowNodeKind;
  label: string;
  explain: string;
  stage: number | null;
  tools: string[];
};

export type FlowEdge = {
  from: string;
  to: string;
  situations: string[];
  default: boolean;
  direction: FlowDirection;
};

export type ToolCall = {
  step_no: number;
  node: string;
  tool: string | null;
  arguments: Record<string, unknown>;
  result: string;
  refs: string[];
  guardrails: {
    layer: string;
    guard: string;
    verdict: "allow" | "reject" | "flag";
    reason: string;
  }[];
  model: string | null;
  duration_ms: number;
  tokens_in: number;
  tokens_out: number;
};

export type PathStep = {
  step: number;
  run_id: string | null;
  from: string;
  to: string;
  situation: string | null;
  suggested: string | null;
  allowed: boolean;
  reason: string;
  direction: FlowDirection;
  backward: boolean;
  at: string | null;
  did: ToolCall[];
  by: MoveBy;
  synthetic: boolean;
};

export type FlowRun = {
  id: string;
  status: string;
  end_status: string | null;
  runtime: string | null;
  autonomy_level: string | null;
  started_at: string | null;
  ended_at: string | null;
  stop_reason: string | null;
  steps: number | null;
  tool_calls: number | null;
};

export type AgentGraph = {
  hub: string;
  nodes: FlowNode[];
  edges: FlowEdge[];
  path: PathStep[];
  runs: FlowRun[];
  current: string | null;
  running: boolean;
  incident_status: string | null;
  human_ask: string | null;
};

/** Live while the agent runs (2 s), otherwise a slower refresh picks up new runs and human moves. */
export function useAgentGraph(incidentId: string | null) {
  const { role } = useRole();
  const path = incidentId
    ? `/agent/graph?incident_id=${encodeURIComponent(incidentId)}`
    : "/agent/graph";
  return useQuery({
    queryKey: [path, role],
    refetchInterval: (q) =>
      (q.state.data as AgentGraph | undefined)?.running ? 2000 : 5000,
    queryFn: async () =>
      isMockMode()
        ? (structuredClone(graphMock) as unknown as AgentGraph)
        : apiFetch<AgentGraph>(path, { role }),
  });
}

/** Start the agent on an incident (needs a role that may approve actions). */
export function useRunAgent(incidentId: string | null) {
  const { role } = useRole();
  const client = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<FlowRun>(
        `/incidents/${encodeURIComponent(incidentId ?? "")}/agent/run`,
        { role, method: "POST", body: {} },
      ),
    onSettled: () => client.invalidateQueries(),
  });
}

/** Plain words for the supervisor's situations (beginner-friendly edge labels). */
export const SITUATION_TEXT: Record<string, string> = {
  new: "new incident",
  users_fine: "users are fine",
  users_hurt: "users are hurt",
  investigated: "evidence gathered",
  cause_found: "cause found",
  cause_missing: "cause not clear",
  impact_known: "impact known",
  plan_allowed: "fix allowed",
  plan_held: "fix needs approval",
  plan_refused: "fix refused by safety",
  acted: "fix applied",
  verifying: "measuring recovery",
  not_recovered: "users not recovered",
  recovered: "users recovered",
  learned: "lessons recorded",
  escalated: "escalated",
  taken_over: "a human took over",
  approved: "approved",
  rejected: "rejected",
  approval_timed_out: "nobody approved in time",
  killed: "kill switch",
  stopped_budget: "budget limit",
  stopped: "stopped by a human",
};

export function situationText(s: string | null): string {
  if (!s) return "";
  return SITUATION_TEXT[s] ?? s.replaceAll("_", " ");
}
