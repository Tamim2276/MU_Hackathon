"use client";

import { useState } from "react";

import {
  useCloseIncident,
  useExecutions,
  useHistory,
  useIndicator,
} from "@/api/hooks";
import type { IncidentDetail } from "@/api/types";
import { useRole } from "@/components/RoleProvider";
import { StatusBadge, type Tone } from "@/components/StatusBadge";
import { describeError, useToast } from "@/components/Toast";
import { pctValue } from "@/lib/format";
import { can, whoCan } from "@/lib/permissions";
import { toBstDateTime } from "@/lib/time";
import { closeBlockedReason, verifyState } from "@/lib/verify";

import { HandOver } from "./HandOver";

function Step({
  n,
  title,
  tone,
  word,
  children,
}: {
  n: number;
  title: string;
  tone: Tone;
  word: string;
  children: React.ReactNode;
}) {
  return (
    <li className="flex flex-col gap-1 border-t border-slate-200 py-3 first:border-t-0">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-slate-900">
          {n}. {title}
        </span>
        <StatusBadge tone={tone}>{word}</StatusBadge>
      </div>
      <div className="text-sm text-slate-800">{children}</div>
    </li>
  );
}

function val(v: unknown): string {
  if (v === null || v === undefined) return "—";
  return typeof v === "string" ? v : JSON.stringify(v);
}

export function VerifyCloseTab({ incident }: { incident: IncidentDetail }) {
  const { role } = useRole();
  const { showError } = useToast();
  const history = useHistory(incident.id);
  const executions = useExecutions(incident.id);
  const close = useCloseIncident(incident.id);
  const indicator = useIndicator(incident.run_id, incident.service);
  const [note, setNote] = useState("");
  const [done, setDone] = useState(false);

  if (history.isPending)
    return <p className="text-sm text-slate-700">Loading verification…</p>;
  if (!history.data)
    return (
      <p role="alert" className="text-sm text-red-800">
        Could not load the history: {describeError(history.error).message}
      </p>
    );

  const s = verifyState(history.data, executions.data ?? []);
  const allowed = can(role, "close_incident");
  const blocked = closeBlockedReason(incident.status, s);
  const verifying = incident.status === "VERIFYING";

  const send = () =>
    close.mutate(
      { note: note.trim() },
      { onSuccess: () => setDone(true), onError: showError },
    );

  return (
    <div className="flex flex-col gap-4">
      <section className="card flex flex-col gap-2" aria-label="Verification">
        <h2 className="text-lg font-semibold text-slate-900">
          Verify, then close
        </h2>
        <p className="text-sm text-slate-700">
          Closing needs a recorded verification: the cause removed <em>and</em>{" "}
          users recovered for the whole hold period. The verifier checks on
          every tick; nothing is assumed from “the action succeeded”.
        </p>
        <ol>
          <Step
            n={1}
            title="Fix applied (cause removed)"
            tone={s.applied ? "ok" : "unknown"}
            word={s.applied ? "applied" : "not yet"}
          >
            {s.applied ? (
              <>
                {s.applied.id} on {s.applied.action_id}:{" "}
                {val(s.applied.before_value)} → {val(s.applied.after_value)} at{" "}
                {toBstDateTime(s.applied.applied_at)}
              </>
            ) : (
              "No execution has been applied yet (Plan & actions tab)."
            )}
          </Step>
          <Step
            n={2}
            title="Users recovered (symptom resolved for the hold period)"
            tone={
              s.verified
                ? "ok"
                : s.failed && !verifying
                  ? "bad"
                  : verifying
                    ? "info"
                    : "unknown"
            }
            word={
              s.verified
                ? "verified"
                : verifying
                  ? "checking each tick"
                  : s.failed
                    ? "failed"
                    : "not yet"
            }
          >
            {s.verified ? (
              <>
                Recovery verified at {toBstDateTime(s.verified.at)} by{" "}
                {s.verified.actor}
                {s.verified.note ? ` — ${s.verified.note}` : ""}
              </>
            ) : verifying ? (
              "The verifier re-measures the user-visible error rate on the tail telemetry; it needs the hold period in a row."
            ) : (
              "Starts after the fix is applied."
            )}
            {s.failed && (
              <p className="mt-1 text-red-800">
                Last failed check ({toBstDateTime(s.failed.at)}):{" "}
                {s.failed.note}
              </p>
            )}
          </Step>
          <Step
            n={3}
            title="Closed by a person"
            tone={s.closure ? "ok" : "unknown"}
            word={s.closure ? "closed" : "open"}
          >
            {s.closure
              ? `Closed by ${s.closure.actor} (${s.closure.role}) at ${toBstDateTime(s.closure.at)}${s.closure.note ? ` — ${s.closure.note}` : ""}`
              : "Only a person can close, and only after step 2."}
          </Step>
        </ol>
      </section>

      {incident.status === "RESOLVED" || done ? (
        <section
          className="card flex flex-col gap-2"
          aria-label="Closure summary"
        >
          <h2 className="text-lg font-semibold text-slate-900">
            Closure summary
          </h2>
          <p className="text-slate-900">
            Error budget used by this incident:{" "}
            <span className="font-semibold">
              {pctValue(
                incident.budget.consumed ??
                  indicator.data?.budget?.consumed_pct,
              )}
            </span>{" "}
            · remaining{" "}
            {pctValue(
              incident.budget.remaining ??
                indicator.data?.budget?.remaining_pct,
            )}{" "}
            of the 30-day budget.
          </p>
          {incident.budget.consumed === null && indicator.data?.budget && (
            <p className="text-xs text-slate-700">
              From the latest indicator snapshot of {incident.run_id} (the
              closure record has no budget field yet).
            </p>
          )}
        </section>
      ) : (
        <section className="card flex flex-col gap-3" aria-label="Close">
          <h2 className="text-lg font-semibold text-slate-900">
            Close the incident
          </h2>
          <label className="flex flex-col gap-1 text-sm">
            <span className="label-caps">Closing note</span>
            <input
              aria-label="Closing note"
              value={note}
              disabled={!allowed}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              className="btn-primary"
              disabled={!allowed || !!blocked || close.isPending}
              title={
                !allowed ? whoCan("close_incident") : (blocked ?? undefined)
              }
              onClick={send}
            >
              {close.isPending ? "Closing…" : "Close incident"}
            </button>
            {allowed && blocked && verifying && (
              <button
                type="button"
                className="rounded-md border border-slate-400 px-4 py-2 text-sm hover:bg-slate-100"
                onClick={send}
                disabled={close.isPending}
              >
                Try to close anyway (shows the refusal)
              </button>
            )}
          </div>
          {!allowed ? (
            <p className="text-sm text-slate-700">{whoCan("close_incident")}</p>
          ) : (
            blocked && <p className="text-sm text-slate-700">{blocked}</p>
          )}
          {s.refusals.length > 0 && (
            <p className="text-sm text-amber-900">
              {s.refusals.length} close attempt(s) refused without a
              verification — recorded in the history.
            </p>
          )}
        </section>
      )}
      <HandOver incident={incident} />
    </div>
  );
}
