"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/api/client";
import type {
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

export function useScenarios() {
  return useApiGet<ScenarioInfo[]>("/scenarios");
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
