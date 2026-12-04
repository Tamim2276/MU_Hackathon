import type { Run } from "@/api/types";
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

export function RunsTable({ runs }: { runs: Run[] }) {
  if (runs.length === 0)
    return (
      <p className="text-sm text-slate-500">
        No runs yet. Replay a scenario above.
      </p>
    );
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-xs text-slate-500 uppercase">
        <tr>
          <th className="py-1">Run</th>
          <th>Scenario</th>
          <th>Reading</th>
          <th>Status</th>
          <th>Scenario clock</th>
          <th>Progress</th>
          <th>Speed</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((run) => {
          const pct = progressPct(run);
          return (
            <tr key={run.id} className="border-t border-slate-100">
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
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
