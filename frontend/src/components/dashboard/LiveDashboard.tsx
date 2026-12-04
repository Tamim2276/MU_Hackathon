"use client";

import { useDashboardSummary } from "@/api/hooks";
import { describeError } from "@/components/Toast";

import { DashboardView } from "./DashboardView";

/** Polls GET /dashboard/summary every 2 s (14B-1). An outage shows inline instead of a toast every 2 s. */
export function LiveDashboard() {
  const { data, error, isPending } = useDashboardSummary();
  if (isPending) return <p className="text-slate-500">Loading dashboard…</p>;
  return (
    <div className="space-y-3">
      {error && (
        <div
          role="alert"
          className="rounded border border-red-300 bg-red-50 p-3 text-sm"
        >
          <strong>{describeError(error).title}</strong> —{" "}
          {describeError(error).message}
          {data ? " (showing the last good data)" : ""}
        </div>
      )}
      {data && <DashboardView data={data} />}
    </div>
  );
}
