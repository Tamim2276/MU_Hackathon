import Link from "next/link";

import type { IncidentSummary, Run } from "@/api/types";
import { StatusBadge } from "@/components/StatusBadge";
import { severityTone } from "@/lib/incidents";
import { toBst } from "@/lib/time";

/** Share of the fixture window the scenario clock has passed (0–100). */
export function progressPct(run: Run): number {
  if (!run.clock_at) return 0;
  const start = Date.parse(run.window_start);
  const end = Date.parse(run.window_end);
  const at = Date.parse(run.clock_at);
  if (end <= start) return 100;
  return Math.max(
    0,
    Math.min(100, Math.round(((at - start) / (end - start)) * 100)),
  );
}

/** Incidents opened by one run, newest first (so a replay leads straight to what it caused). */
export function incidentsOf(
  runId: string,
  incidents: IncidentSummary[],
): IncidentSummary[] {
  return incidents
    .filter((i) => i.run_id === runId)
    .sort((a, b) => b.id.localeCompare(a.id));
}

export function RunsTable({
  runs,
  incidents = [],
}: {
  runs: Run[];
  incidents?: IncidentSummary[];
}) {
  if (runs.length === 0)
    return (
      <p className="text-sm text-slate-600">
        No runs yet. Replay a scenario above.
      </p>
    );
  return (
    <table className="w-full text-sm">
      <thead className="label-caps text-left">
        <tr>
          <th className="py-1">Run</th>
          <th>Scenario</th>
          <th>Reading</th>
          <th>Status</th>
          <th>Scenario clock</th>
          <th>Progress</th>
          <th>Speed</th>
          <th>Incidents</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((run) => {
          const pct = progressPct(run);
          return (
            <tr key={run.id} className="row-hover border-t border-slate-200">
              <td className="py-1 font-mono">{run.id}</td>
              <td>{run.scenario}</td>
              <td>{run.reading}</td>
              <td>{run.status}</td>
              <td>{toBst(run.clock_at)}</td>
              <td>
                <div className="flex items-center gap-2">
                  <progress
                    aria-label={`${run.id} progress`}
                    max={100}
                    value={pct}
                    className="h-2 w-24"
                  />
                  <span>{run.status === "tail" ? "tail" : `${pct}%`}</span>
                </div>
              </td>
              <td>{run.speed}×</td>
              <td>
                {incidentsOf(run.id, incidents).length === 0 ? (
                  <span className="text-slate-600">
                    {run.status === "replaying" ? "watching…" : "none"}
                  </span>
                ) : (
                  <span className="flex flex-wrap gap-2">
                    {incidentsOf(run.id, incidents).map((i) => (
                      <Link
                        key={i.id}
                        href={`/incidents/${encodeURIComponent(i.id)}`}
                        className="inline-flex items-center gap-1 font-mono font-semibold text-emerald-800 hover:underline"
                      >
                        {i.id}
                        <StatusBadge tone={severityTone(i.severity)}>
                          {i.severity ?? "—"}
                        </StatusBadge>
                        →
                      </Link>
                    ))}
                  </span>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
