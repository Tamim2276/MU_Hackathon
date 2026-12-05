"use client";

import {
  useExecutions,
  useHistory,
  useProposePlanFromCause,
} from "@/api/hooks";
import type { IncidentDetail } from "@/api/types";
import { ActAs } from "@/components/ActAs";
import { useRole } from "@/components/RoleProvider";
import { useToast } from "@/components/Toast";
import { can } from "@/lib/permissions";
import { doNow, type DetailTab } from "@/lib/story";
import { verifyState } from "@/lib/verify";

/** "What should I do now?" — one main button chosen from the status (final plan, track 3, step 2). */
export function DoNowCard({
  incident,
  onOpen,
}: {
  incident: IncidentDetail;
  onOpen: (tab: DetailTab) => void;
}) {
  const { role } = useRole();
  const { showError } = useToast();
  const propose = useProposePlanFromCause(incident.id);
  const executions = useExecutions(incident.id);
  const history = useHistory(incident.id);
  const execs = Array.isArray(executions.data) ? executions.data : undefined;
  const verified =
    Array.isArray(history.data) &&
    !!verifyState(history.data, execs ?? []).verified;
  const next = doNow(incident, execs, verified);
  const allowed = !next.action?.permission || can(role, next.action.permission);
  return (
    <section
      aria-label="What should I do now?"
      className="card flex flex-col gap-3 border-2 border-emerald-700 p-5"
    >
      <span className="label-caps">What should I do now?</span>
      <h2 className="flex items-center gap-2 text-xl font-semibold text-slate-900">
        {next.waiting && (
          <span
            aria-hidden
            className="inline-block h-3 w-3 animate-pulse rounded-full bg-sky-600"
          />
        )}
        {next.title}
      </h2>
      {next.text && <p className="text-slate-800">{next.text}</p>}
      {next.action?.permission && (
        <ActAs
          permission={next.action.permission}
          verb={next.action.verb ?? "do this"}
        />
      )}
      {next.action && (
        <button
          type="button"
          className={
            next.waiting
              ? "self-start rounded-md border border-slate-400 px-4 py-2 text-sm hover:bg-slate-100"
              : "btn-primary self-start px-6 py-3 text-base"
          }
          disabled={!allowed || propose.isPending}
          onClick={() => {
            const action = next.action!;
            if (action.run === "propose")
              propose.mutate(
                {},
                { onSuccess: () => onOpen(action.tab), onError: showError },
              );
            else onOpen(action.tab);
          }}
        >
          {propose.isPending ? "Preparing the plan…" : next.action.label}
          {!next.waiting && " →"}
        </button>
      )}
    </section>
  );
}
