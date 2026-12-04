"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { useIncident, useRuns } from "@/api/hooks";
import { describeError } from "@/components/Toast";

import { AgentTab } from "./AgentTab";
import { CauseTab } from "./CauseTab";
import { ImpactTab } from "./ImpactTab";
import { HistoryTab } from "./HistoryTab";
import { PlanTab } from "./PlanTab";
import { VerifyCloseTab } from "./VerifyCloseTab";
import { IncidentHeader } from "./IncidentHeader";
import { OverviewTab } from "./OverviewTab";

export const TABS = [
  "Overview",
  "Cause",
  "Impact",
  "Plan & actions",
  "Verify & close",
  "History",
  "Agent",
] as const;
type Tab = (typeof TABS)[number];

/** Open the tab where the next human step is, so the flow needs no hunting (UX for CP2). */
export function defaultTab(status: string): Tab {
  if (["PLANNING", "AWAITING_APPROVAL", "EXECUTING"].includes(status))
    return "Plan & actions";
  if (["VERIFYING", "RESOLVED"].includes(status)) return "Verify & close";
  if (status === "NEEDS_REVIEW") return "Cause";
  return "Overview";
}

export function IncidentDetailView({ id }: { id: string }) {
  const [chosen, setTab] = useState<Tab | null>(null);
  const incident = useIncident(id);
  const runs = useRuns();

  if (incident.isPending)
    return <p className="text-sm text-slate-700">Loading {id}…</p>;
  if (!incident.data)
    return (
      <div className="card flex flex-col gap-2">
        <p role="alert" className="text-red-800">
          Could not load {id}: {describeError(incident.error).message}
        </p>
        <Link href="/incidents" className="text-emerald-800 underline">
          Back to incidents
        </Link>
      </div>
    );

  const inc = incident.data;
  const tab = chosen ?? defaultTab(inc.status);
  const run = runs.data?.find((r) => r.id === inc.run_id);
  return (
    <div className="flex flex-col gap-4">
      <Link
        href="/incidents"
        className="text-sm text-emerald-800 hover:underline"
      >
        ← All incidents
      </Link>
      <IncidentHeader incident={inc} run={run} />
      <div
        role="tablist"
        aria-label="Incident sections"
        className="flex gap-1 border-b border-slate-300"
      >
        {TABS.map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            aria-selected={tab === t}
            onClick={() => setTab(t)}
            className={`-mb-px rounded-t-md border-b-2 px-4 py-2 text-sm font-medium transition-colors ${
              tab === t
                ? "border-emerald-700 bg-emerald-50 font-semibold text-emerald-800"
                : "border-transparent text-slate-700 hover:border-slate-400 hover:bg-slate-100"
            }`}
          >
            {t}
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-label={tab}>
        {tab === "Overview" && (
          <OverviewTab runId={inc.run_id} service={inc.service} />
        )}
        {tab === "Cause" && (
          <CauseTab incidentId={inc.id} status={inc.status} />
        )}
        {tab === "Impact" && <ImpactTab incident={inc} />}
        {tab === "Plan & actions" && <PlanTab incident={inc} />}
        {tab === "Verify & close" && <VerifyCloseTab incident={inc} />}
        {tab === "History" && <HistoryTab incidentId={inc.id} />}
        {tab === "Agent" && <AgentTab incident={inc} />}
      </div>
    </div>
  );
}

/** Reads `[id]` from the route (decoded) and renders the detail view. */
export function IncidentDetailFromRoute() {
  const params = useParams<{ id: string }>();
  return <IncidentDetailView id={decodeURIComponent(params.id)} />;
}
