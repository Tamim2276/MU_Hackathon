"use client";

import { useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/api/client";
import type { DashboardSummary, SystemStatus } from "@/api/types";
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
