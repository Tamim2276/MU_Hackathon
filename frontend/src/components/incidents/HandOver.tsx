"use client";

import { useState } from "react";

import { apiBase, isMockMode } from "@/api/config";
import { useIncidentReason } from "@/api/hooks";
import type { IncidentDetail } from "@/api/types";
import { useRole } from "@/components/RoleProvider";
import { useToast } from "@/components/Toast";
import { can, whoCan, type Permission } from "@/lib/permissions";

type Verb = "escalate" | "resume" | "reopen";

/** Which hand-over move fits the status (lifecycle 4.14), with its permission and button text. */
export function handOverFor(
  status: string,
): { verb: Verb; permission: Permission; label: string; help: string } | null {
  if (status === "ESCALATED")
    return {
      verb: "resume",
      permission: "approve_action",
      label: "Resume (back to planning)",
      help: "A human takes the incident back from escalation; the reason is kept in the history.",
    };
  if (status === "RESOLVED")
    return {
      verb: "reopen",
      permission: "reopen_incident",
      label: "Reopen",
      help: "Reopening keeps the original closure in the history.",
    };
  if (["DETECTED", "NEEDS_REVIEW"].includes(status)) return null; // the lifecycle allows no escalation here
  return {
    verb: "escalate",
    permission: "approve_action",
    label: "Escalate to a human owner",
    help: "Stops automation for this incident and hands it over with the evidence bundle.",
  };
}

export function HandOver({ incident }: { incident: IncidentDetail }) {
  const { role } = useRole();
  const { showError } = useToast();
  const move = handOverFor(incident.status);
  const mutation = useIncidentReason(incident.id, move?.verb ?? "escalate");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const bundle = `${apiBase()}/incidents/${encodeURIComponent(incident.id)}/evidence-bundle`;

  const allowed = move ? can(role, move.permission) : false;
  const send = () => {
    if (reason.trim().length < 5)
      return setError("Give a reason (at least 5 characters).");
    setError(null);
    mutation.mutate(
      { reason: reason.trim() },
      { onSuccess: () => setReason(""), onError: showError },
    );
  };

  return (
    <section className="card flex flex-col gap-3" aria-label="Hand over">
      <h2 className="text-lg font-semibold text-slate-900">Hand-over</h2>
      {move ? (
        <>
          <p className="text-sm text-slate-700">{move.help}</p>
          <div className="flex flex-wrap items-end gap-3">
            <label className="flex min-w-72 flex-1 flex-col gap-1 text-sm">
              <span className="label-caps">Reason</span>
              <input
                aria-label="Hand-over reason"
                value={reason}
                disabled={!allowed}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
            <button
              type="button"
              className={
                move.verb === "escalate"
                  ? "rounded-md border border-red-700 bg-white px-4 py-2 text-sm font-medium text-red-800 hover:bg-red-50 disabled:cursor-not-allowed"
                  : "btn-primary"
              }
              disabled={!allowed || mutation.isPending}
              title={allowed ? undefined : whoCan(move.permission)}
              onClick={send}
            >
              {mutation.isPending ? "Sending…" : move.label}
            </button>
          </div>
          {!allowed && (
            <p className="text-sm text-slate-700">{whoCan(move.permission)}</p>
          )}
          {error && (
            <p role="alert" className="text-sm text-red-800">
              {error}
            </p>
          )}
        </>
      ) : (
        <p className="text-sm text-slate-700">
          Nothing to hand over while the incident is {incident.status}: review
          the cause first.
        </p>
      )}
      {!isMockMode() && (
        <a
          href={bundle}
          target="_blank"
          rel="noreferrer"
          className="self-start text-sm text-emerald-800 underline"
        >
          Open the evidence bundle (JSON: incident, cause or what is missing,
          impact, plans, executions, history)
        </a>
      )}
    </section>
  );
}
