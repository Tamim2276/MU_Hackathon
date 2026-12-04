import { useApiGet } from "@/api/hooks";

/** GET /telemetry/status (A9): which telemetry path answers now, and our own query count (14C-1, 14C-3). */
export type TelemetryStatus = {
  mode: "fixture" | "live" | "failover" | "unknown";
  path_in_use: "live" | "fixture-db" | "unknown";
  breaker?: string;
  last_failover_at?: string | null;
  last_error?: string | null;
  query_rate_per_second?: number;
  queries_total?: Record<string, number>;
};

export function useTelemetryStatus() {
  return useApiGet<TelemetryStatus>("/telemetry/status", { refetchMs: 5000 });
}

/** The backup-path banner shows only when a live path was configured and the fixture store is answering. */
export function onBackupPath(s: TelemetryStatus | undefined): boolean {
  return !!s && s.mode !== "fixture" && s.path_in_use === "fixture-db";
}
