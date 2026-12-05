"use client";

import { useState } from "react";

import { useIncidents } from "@/api/hooks";

import { AgentFlowGraph } from "./AgentFlowGraph";

/** Pick an incident and see how the agent handled it (the /agent page). */
export function AgentFlowExplorer() {
  const incidents = useIncidents("/incidents");
  const [picked, setPicked] = useState<string | null>(null);
  const list = [...(incidents.data ?? [])].sort((a, b) =>
    b.id.localeCompare(a.id),
  );
  const incidentId = picked ?? list[0]?.id ?? null;

  return (
    <section
      className="card flex flex-col gap-3"
      aria-label="Agent flow explorer"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Agent flow</h2>
          <p className="muted text-sm">
            How the agent moved through an incident, step by step, from
            detection to the fix.
          </p>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <span className="text-slate-700">Incident</span>
          <select
            aria-label="Incident"
            className="rounded border border-slate-300 bg-white px-2 py-1"
            value={incidentId ?? ""}
            onChange={(e) => setPicked(e.target.value || null)}
          >
            {list.length === 0 && <option value="">no incidents yet</option>}
            {list.map((i) => (
              <option key={i.id} value={i.id}>
                {i.id} · {i.service} ·{" "}
                {i.status.replaceAll("_", " ").toLowerCase()}
              </option>
            ))}
          </select>
        </label>
      </div>
      {list.length === 0 && !incidents.isPending && (
        <p className="text-sm text-slate-700">
          No incidents yet. Start a scenario on the Scenarios page; when an
          incident opens, its agent flow appears here. Below is the map of every
          move the agent is allowed to make.
        </p>
      )}
      <AgentFlowGraph incidentId={incidentId} />
    </section>
  );
}
