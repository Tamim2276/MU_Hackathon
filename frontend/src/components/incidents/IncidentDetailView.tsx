"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useRef, useState } from "react";

import { useIncident, useRuns } from "@/api/hooks";
import { describeError } from "@/components/Toast";
import { useMode } from "@/lib/prefs";
import type { DetailTab } from "@/lib/story";

import { AgentTab } from "./AgentTab";
import { CauseTab } from "./CauseTab";
import { ImpactTab } from "./ImpactTab";
import { HistoryTab } from "./HistoryTab";
import { PlanTab } from "./PlanTab";
import { VerifyCloseTab } from "./VerifyCloseTab";
import { IncidentHeader } from "./IncidentHeader";
import { OverviewTab } from "./OverviewTab";
import { AgentFlowSlot } from "./story/AgentFlowSlot";
import { DoNowCard } from "./story/DoNowCard";
import { StepBar } from "./story/StepBar";
import { StorySummary } from "./story/StorySummary";

export const TABS = [
  "Overview",
  "Cause",
  "Impact",
  "Plan & actions",
  "Verify & close",
  "History",
  "Agent",
] as const satisfies readonly DetailTab[];
type Tab = (typeof TABS)[number];

/** Open the tab where the next human step is, so the flow needs no hunting (UX for CP2). */
export function defaultTab(status: string): Tab {
  if (["PLANNING", "AWAITING_APPROVAL", "EXECUTING"].includes(status))
    return "Plan & actions";
  if (["VERIFYING", "RESOLVED"].includes(status)) return "Verify & close";
  if (status === "NEEDS_REVIEW") return "Cause";
  return "Overview";
}

/**
 * The incident as a story (final plan, track 3): step bar, "What should I do now?", each step in plain
 * words, the agent graph, and — under "Show details" — every expert tab, unchanged.
 * Expert mode opens the details by default.
 */
export function IncidentDetailView({ id }: { id: string }) {
  const [mode] = useMode();
  const [chosen, setTab] = useState<Tab | null>(null);
  const [opened, setOpened] = useState<boolean | null>(null);
  const details = useRef<HTMLDivElement>(null);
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
  const open = opened ?? mode === "expert";
  const run = runs.data?.find((r) => r.id === inc.run_id);
  const openTab = (t: DetailTab) => {
    setTab(t);
    setOpened(true);
    // let the details render, then bring them into view
    setTimeout(
      () =>
        details.current?.scrollIntoView?.({
          behavior: "smooth",
          block: "start",
        }),
      0,
    );
  };

  return (
    <div className="flex flex-col gap-4">
      <Link
        href="/incidents"
        className="text-sm text-emerald-800 hover:underline"
      >
        ← All incidents
      </Link>
      <IncidentHeader incident={inc} run={run} />
      <StepBar status={inc.status} closed={!!inc.closed_at} onOpen={openTab} />
      <DoNowCard incident={inc} onOpen={openTab} />
      <StorySummary incident={inc} onOpen={openTab} />
      <AgentFlowSlot incident={inc} onOpen={openTab} />

      <div ref={details} className="flex flex-col gap-3">
        <button
          type="button"
          aria-expanded={open}
          aria-controls="incident-details"
          onClick={() => setOpened(!open)}
          className="self-start rounded-md border border-slate-400 bg-white px-4 py-2 text-sm font-semibold hover:bg-slate-100"
        >
          {open ? "Hide details" : "Show details (for experts)"}
        </button>
        {open && (
          <div id="incident-details" className="flex flex-col gap-3">
            <div
              role="tablist"
              aria-label="Incident sections"
              className="flex flex-wrap gap-1 border-b border-slate-300"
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
        )}
      </div>
    </div>
  );
}

/** Reads `[id]` from the route (decoded) and renders the detail view. */
export function IncidentDetailFromRoute() {
  const params = useParams<{ id: string }>();
  return <IncidentDetailView id={decodeURIComponent(params.id)} />;
}
