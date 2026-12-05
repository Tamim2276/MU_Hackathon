"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useIncidents, useRuns } from "@/api/hooks";
import type { RunStatus } from "@/api/types";

export const RUN_TEXT: Record<RunStatus, string> = {
  ingesting: "Loading the data…",
  replaying:
    "Replaying the traffic: the platform watches it as if it were live…",
  tail: "Finishing the replay…",
  analysed: "Replay finished.",
  stopped: "Stopped.",
  failed: "The run failed.",
};

/**
 * After a run starts: plain progress, then the incident as soon as one opens. Beginners are taken there
 * (autoOpen); the link stays for anyone who came back to this page.
 */
export function RunProgress({
  runId,
  autoOpen = false,
}: {
  runId: string;
  autoOpen?: boolean;
}) {
  const router = useRouter();
  const runs = useRuns();
  const incidents = useIncidents(
    `/incidents?run_id=${encodeURIComponent(runId)}`,
  );
  const run = runs.data?.find((r) => r.id === runId);
  const first = incidents.data?.[0];
  useEffect(() => {
    if (autoOpen && first)
      router.push(`/incidents/${encodeURIComponent(first.id)}`);
  }, [autoOpen, first, router]);
  return (
    <div
      role="status"
      className="flex flex-col gap-2 rounded-md border border-emerald-700 bg-emerald-50 p-3 text-sm"
    >
      <p>
        <strong>{runId}</strong> started.{" "}
        {run ? RUN_TEXT[run.status] : "Starting…"}
      </p>
      {first ? (
        <Link
          href={`/incidents/${encodeURIComponent(first.id)}`}
          className="btn-primary self-start no-underline"
        >
          Open the incident ({first.id}) →
        </Link>
      ) : (
        <p className="text-slate-700">
          Waiting for the platform to notice users are failing. The incident
          appears here by itself.
        </p>
      )}
    </div>
  );
}
