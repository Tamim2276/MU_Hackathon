"use client";

import { useIncidentAttribution, useIndicator, usePlans } from "@/api/hooks";
import type { IncidentDetail } from "@/api/types";
import { Term } from "@/components/Term";
import { pct } from "@/lib/format";
import {
  causeText,
  currentStep,
  detectedRate,
  failingText,
  planText,
  SEVERITY_TEXT,
  STEP_TAB,
  STEPS,
  type DetailTab,
} from "@/lib/story";

function Card({
  n,
  title,
  done,
  children,
  onOpen,
}: {
  n: number;
  title: (typeof STEPS)[number];
  done: boolean;
  children: React.ReactNode;
  onOpen: (tab: DetailTab) => void;
}) {
  return (
    <li
      className={`card flex flex-col gap-1 p-4 ${done ? "" : "opacity-70"}`}
      aria-label={`${n}. ${title}`}
    >
      <span className="label-caps">
        {n}. {title}
      </span>
      <div className="text-sm text-slate-900">{children}</div>
      <button
        type="button"
        className="self-start text-xs text-emerald-800 underline"
        onClick={() => onOpen(STEP_TAB[title])}
      >
        Show details
      </button>
    </li>
  );
}

/** Each step in plain words (final plan, track 3, step 2); the expert tabs stay under "Show details". */
export function StorySummary({
  incident,
  onOpen,
}: {
  incident: IncidentDetail;
  onOpen: (tab: DetailTab) => void;
}) {
  const indicator = useIndicator(incident.run_id, incident.service);
  const cause = useIncidentAttribution(incident.id);
  const plans = usePlans(incident.id);
  const at = currentStep(incident.status, !!incident.closed_at);
  const atDetection = failingText(
    detectedRate(incident.summary),
    incident.service,
  );
  const now = indicator.data?.no_data ? null : indicator.data?.error_rate;
  const reached = (i: number) => i <= at;

  return (
    <ol
      aria-label="The incident in plain words"
      className="grid gap-3 md:grid-cols-2 xl:grid-cols-3"
    >
      <Card n={1} title="What happened" done={reached(0)} onOpen={onOpen}>
        <p className="font-semibold">
          {atDetection
            ? `When it was detected, ${atDetection.replace(" are failing", " were failing")}.`
            : `Users of ${incident.service} are getting errors.`}
        </p>
        {now !== null && now !== undefined && (
          <p className="text-slate-700">
            Over the whole measured window: {pct(now)} of requests failed.
          </p>
        )}
      </Card>
      <Card n={2} title="Why" done={reached(1)} onOpen={onOpen}>
        <p>
          {!cause.data && at > 1 && !cause.isError
            ? "Loading the cause…"
            : causeText(cause.data)}
        </p>
        {cause.data &&
          Array.isArray(cause.data.injections) &&
          cause.data.injections.length > 0 && (
            <p className="mt-1 text-amber-900">
              Some evidence contained instructions aimed at the AI. They were
              flagged and ignored.
            </p>
          )}
      </Card>
      <Card n={3} title="Who is affected" done={reached(2)} onOpen={onOpen}>
        <p>
          {incident.severity
            ? SEVERITY_TEXT[incident.severity]
            : "Not measured yet."}{" "}
          {incident.severity && (
            <span className="text-slate-700">
              (<Term term="severity">{incident.severity}</Term>)
            </span>
          )}
        </p>
        {incident.severity_reason && (
          <p className="text-slate-700">{incident.severity_reason}</p>
        )}
      </Card>
      <Card n={4} title="Fix plan" done={reached(3)} onOpen={onOpen}>
        <p>{planText(plans.data)}</p>
      </Card>
      <Card n={5} title="Approve" done={reached(4)} onOpen={onOpen}>
        <p>
          {at > 4
            ? "Approved by a person."
            : incident.status === "AWAITING_APPROVAL"
              ? "Waiting for you: nothing changes until a person approves."
              : incident.status === "ESCALATED"
                ? "Stopped: a person must decide."
                : "Not yet: the plan comes first."}
        </p>
      </Card>
      <Card n={6} title="Is it fixed?" done={reached(5)} onOpen={onOpen}>
        <p>
          {incident.closed_at || incident.status === "RESOLVED"
            ? "Yes: users recovered and the incident is closed."
            : incident.status === "VERIFYING"
              ? "Checking that users recovered…"
              : incident.status === "EXECUTING"
                ? "The fix is being applied."
                : "Not yet."}
        </p>
      </Card>
    </ol>
  );
}
