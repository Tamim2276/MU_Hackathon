"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/api/client";
import type {
  DashboardSummary,
  IncidentSummary,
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
