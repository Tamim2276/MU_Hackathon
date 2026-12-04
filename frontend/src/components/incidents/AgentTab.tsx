"use client";

import { notServed, useAgentRuns, useTrajectory } from "@/api/agent";
import type { IncidentDetail } from "@/api/types";
import { TrajectoryPlayer } from "@/components/agent/TrajectoryPlayer";
import { describeError } from "@/components/Toast";

/** Latest agent run of this incident and its trajectory (A6, R15). */
export function AgentTab({ incident }: { incident: IncidentDetail }) {
  const runs = useAgentRuns(incident.id);
  const latest = runs.data
    ?.filter((r) => r.incident_id === incident.id)
    .sort((a, b) => a.id.localeCompare(b.id))
    .at(-1);
  const trajectory = useTrajectory(latest?.id ?? null);

  if (runs.isPending)
    return <p className="text-sm text-slate-700">Loading agent runs…</p>;
  if (runs.error)
    return (
      <p className="card text-sm text-slate-800">
        {notServed(runs.error)
          ? "The agent API is not on this server yet (R7). This tab fills in when it lands."
          : `Could not load agent runs: ${describeError(runs.error).message}`}
      </p>
    );
  if (!latest)
    return (
      <p className="card text-sm text-slate-800">
        The agent has not run on this incident.
      </p>
    );
  if (trajectory.isPending)
    return <p className="text-sm text-slate-700">Loading the trajectory…</p>;
  if (!trajectory.data)
    return (
      <p role="alert" className="card text-sm text-red-800">
        Could not load the trajectory: {describeError(trajectory.error).message}
      </p>
    );
  return (
    <TrajectoryPlayer
      trajectory={trajectory.data}
      evidenceRunId={incident.run_id}
    />
  );
}
