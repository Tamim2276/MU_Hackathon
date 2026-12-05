"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, apiFetchWithStatus } from "@/api/client";
import type {
  AlertsResponse,
  ApprovalBody,
  Execution,
  ExecuteResponse,
  Plan,
  PlanCreateBody,
  Reading,
  Attribution,
  AttributionDecisionBody,
  ChangeEvent,
  EvidenceLookup,
  HistoryEntry,
  SeverityPatch,
  DashboardSummary,
  IncidentDetail,
  IncidentSummary,
  IndicatorSnapshot,
  Run,
  ScenarioInfo,
  StartRunRequest,
  SystemStatus,
} from "@/api/types";
import { useRole } from "@/components/RoleProvider";

/** GET with the acting role; the role is part of the cache key so a switch refetches. */
export function useApiGet<T>(
  path: string,
  options: { refetchMs?: number; enabled?: boolean } = {},
) {
  const { role } = useRole();
  return useQuery({
    queryKey: [path, role],
    queryFn: () => apiFetch<T>(path, { role }),
    refetchInterval: options.refetchMs,
    enabled: options.enabled ?? true,
  });
}

export function useSystemStatus() {
  return useApiGet<SystemStatus>("/system/status", { refetchMs: 5000 });
}

/** The live dashboard refreshes every 2 s (14B-1). */
export function useDashboardSummary() {
  return useApiGet<DashboardSummary>("/dashboard/summary", { refetchMs: 2000 });
}

/** A GET /scenarios row as Yeaser's API sends it: one row per scenario and reading. */
type ScenarioRow = {
  scenario: string;
  reading: string;
  kind: string;
  title: string;
  requirements?: string[];
};

/**
 * Group the API's (scenario, reading) rows into one entry per scenario with its readings. Rows already
 * in the grouped shape (mocks) pass through.
 */
export function normalizeScenarios(
  rows: (ScenarioRow | ScenarioInfo)[],
): ScenarioInfo[] {
  const out = new Map<string, ScenarioInfo>();
  for (const row of rows) {
    if ("readings" in row) {
      out.set(row.id, row);
      continue;
    }
    const kind: ScenarioInfo["kind"] =
      row.kind === "part1" || row.kind === "corrected"
        ? "part1"
        : row.kind === "advanced" ||
            row.kind === "variant" ||
            row.kind === "agentic"
          ? row.kind
          : "variant";
    const prev = out.get(row.scenario);
    const reading = row.reading as Reading;
    if (prev) {
      if (!prev.readings.includes(reading)) prev.readings.push(reading);
    } else {
      out.set(row.scenario, {
        id: row.scenario,
        title: row.title,
        kind,
        readings: [reading],
        requirements: row.requirements ?? [],
      });
    }
  }
  return [...out.values()];
}

export function useScenarios(dataset?: string) {
  const { role } = useRole();
  const path =
    dataset && dataset !== "bundled"
      ? `/scenarios?dataset=${encodeURIComponent(dataset)}`
      : "/scenarios";
  return useQuery({
    queryKey: ["/scenarios", dataset ?? "bundled", role],
    queryFn: async () =>
      normalizeScenarios(
        await apiFetch<(ScenarioRow | ScenarioInfo)[]>(path, { role }),
      ),
  });
}

/** Runs table with the scenario clock; polled every 2 s while replays advance. */
export function useRuns() {
  return useApiGet<Run[]>("/runs", { refetchMs: 2000 });
}

/** POST /runs — replay a scenario into the platform (loading a fixture is not detecting, §3). */
export function useStartRun() {
  const { role } = useRole();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: StartRunRequest) =>
      apiFetch<Run>("/runs", { role, method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["/runs"] }),
  });
}

/** GET /incidents with filters (status / severity / service / run); polled every 5 s. */
export function useIncidents(path: string) {
  return useApiGet<IncidentSummary[]>(path, { refetchMs: 5000 });
}

/** GET /incidents/{id}; polled every 3 s so status moves show up while the worker acts. */
export function useIncident(id: string) {
  return useApiGet<IncidentDetail>(`/incidents/${encodeURIComponent(id)}`, {
    refetchMs: 3000,
  });
}

/** GET /indicators — the latest snapshot of a run + service (Overview tab). */
export function useIndicator(
  runId: string | undefined,
  service: string | undefined,
) {
  const qs = new URLSearchParams({
    run_id: runId ?? "",
    service: service ?? "",
  });
  return useApiGet<IndicatorSnapshot>(`/indicators?${qs.toString()}`, {
    refetchMs: 5000,
    enabled: !!runId && !!service,
  });
}

/** GET /evidence?incident_id= — the latest attribution (404 while none exists yet). */
export function useIncidentAttribution(incidentId: string) {
  return useApiGet<Attribution>(
    `/evidence?incident_id=${encodeURIComponent(incidentId)}`,
    { refetchMs: 5000 },
  );
}

/** GET /evidence/{run}/{ref} for the cited change: commit, author, times, untrusted message. */
export function useChangeEvent(runId: string, ref: string | null) {
  return useApiGet<EvidenceLookup<ChangeEvent>>(
    `/evidence/${encodeURIComponent(runId)}/${encodeURIComponent(ref ?? "")}`,
    { enabled: !!ref },
  );
}

/** POST /incidents/{id}/attribution — confirm / correct / decline (role-gated, R2 + R15). */
export function useDecideAttribution(incidentId: string) {
  const { role } = useRole();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: AttributionDecisionBody) =>
      apiFetch<unknown>(
        `/incidents/${encodeURIComponent(incidentId)}/attribution`,
        {
          role,
          method: "POST",
          body,
        },
      ),
    onSuccess: () => client.invalidateQueries(),
  });
}

/** GET /history/{id} — the incident's event history (Impact tab reads impact_assessed from it). */
export function useHistory(recordId: string) {
  return useApiGet<HistoryEntry[]>(`/history/${encodeURIComponent(recordId)}`, {
    refetchMs: 5000,
  });
}

/** PATCH /incidents/{id} {severity, reason} — change severity with a reason (change_severity). */
export function useChangeSeverity(incidentId: string) {
  const { role } = useRole();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: SeverityPatch) =>
      apiFetch<unknown>(`/incidents/${encodeURIComponent(incidentId)}`, {
        role,
        method: "PATCH",
        body,
      }),
    onSuccess: () => client.invalidateQueries(),
  });
}

const incidentPath = (id: string) => `/incidents/${encodeURIComponent(id)}`;

/** GET /incidents/{id}/plans — every version, newest last. */
export function usePlans(incidentId: string) {
  return useApiGet<Plan[]>(`${incidentPath(incidentId)}/plans`, {
    refetchMs: 3000,
  });
}

/** GET /incidents/{id}/executions — before/after values once the worker applied them. */
export function useExecutions(incidentId: string) {
  return useApiGet<Execution[]>(`${incidentPath(incidentId)}/executions`, {
    refetchMs: 2000,
  });
}

function useIncidentMutation<B, R>(
  incidentId: string,
  method: "POST" | "PATCH",
  suffix: string,
) {
  const { role } = useRole();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: B) =>
      apiFetch<R>(`${incidentPath(incidentId)}${suffix}`, {
        role,
        method,
        body,
      }),
    onSuccess: () => client.invalidateQueries(),
  });
}

/** POST /incidents/{id}/plans — the recovery ladder for the attributed mechanism, with safety verdicts. */
export function useProposePlan(incidentId: string) {
  return useIncidentMutation<PlanCreateBody, Plan>(
    incidentId,
    "POST",
    "/plans",
  );
}

/** POST /incidents/{id}/approvals — approve / reject / escalate one exact action (args hash). */
export function useDecideApproval(incidentId: string) {
  return useIncidentMutation<ApprovalBody, Plan>(
    incidentId,
    "POST",
    "/approvals",
  );
}

/**
 * POST /incidents/{id}/actions with an Idempotency-Key. Resolves with the HTTP status: 202 = queued now,
 * 200 = the same key was seen before (a replay: recorded, no second effect).
 */
export function useExecuteAction(incidentId: string) {
  const { role } = useRole();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ actionId, key }: { actionId: string; key: string }) =>
      apiFetchWithStatus<ExecuteResponse>(
        `${incidentPath(incidentId)}/actions`,
        {
          role,
          method: "POST",
          body: { action_id: actionId },
          headers: { "Idempotency-Key": key },
        },
      ),
    onSuccess: () => client.invalidateQueries(),
  });
}

/** POST /incidents/{id}/closure {note} — human closure; 409 VERIFICATION_MISSING without a verification. */
export function useCloseIncident(incidentId: string) {
  return useIncidentMutation<{ note: string }, unknown>(
    incidentId,
    "POST",
    "/closure",
  );
}

/** GET /evidence/{run}/{ref} — one evidence item for the viewer page. */
export function useEvidenceItem(runId: string, ref: string) {
  return useApiGet<EvidenceLookup>(
    `/evidence/${encodeURIComponent(runId)}/${encodeURIComponent(ref)}`,
  );
}

/** POST /incidents/{id}/{escalate|resume|reopen} {reason} — human hand-over (closure.py). */
export function useIncidentReason(
  incidentId: string,
  verb: "escalate" | "resume" | "reopen",
) {
  return useIncidentMutation<{ reason: string }, unknown>(
    incidentId,
    "POST",
    `/${verb}`,
  );
}

/** POST /incidents/{id}/plans {} — the planner reads the attribution's plan_request. */
export function useProposePlanFromCause(incidentId: string) {
  return useIncidentMutation<Partial<PlanCreateBody>, Plan>(
    incidentId,
    "POST",
    "/plans",
  );
}

/** GET /alerts — the three platform alerts; reading it also runs the dead-man's switch check. */
export function useAlerts() {
  return useApiGet<AlertsResponse>("/alerts", { refetchMs: 5000 });
}
