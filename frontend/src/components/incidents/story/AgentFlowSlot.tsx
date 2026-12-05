"use client";

import { AgentFlowGraph } from "@/components/agent/flow/AgentFlowGraph";
import type { IncidentDetail } from "@/api/types";
import type { DetailTab } from "@/lib/story";

/** The agent section of the story: Ragib's live graph (contract C1), plus the step-by-step trajectory. */
export function AgentFlowSlot({
  incident,
  onOpen,
}: {
  incident: IncidentDetail;
  onOpen: (tab: DetailTab) => void;
}) {
  return (
    <section
      aria-label="How the AI worked"
      className="card flex flex-col gap-3 p-4"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold text-slate-900">
          How the AI worked on this
        </h2>
        <button
          type="button"
          className="rounded-md border border-slate-400 px-3 py-1.5 text-sm hover:bg-slate-100"
          onClick={() => onOpen("Agent")}
        >
          Show every step as a list
        </button>
      </div>
      <p className="text-sm text-slate-700">
        Each box is one AI agent. Coloured, numbered arrows are the path it
        took; click a box to see what that agent did, in plain words.
      </p>
      <AgentFlowGraph incidentId={incident.id} />
    </section>
  );
}
