"use client";

import Link from "next/link";
import { useState } from "react";

import {
  AUTONOMY_LEVELS,
  notServed,
  useAgentRuns,
  useAutonomy,
  useInjections,
  useKillSwitch,
  useSetAutonomy,
  useViolations,
  type Autonomy,
  type AutonomyLevel,
} from "@/api/agent";
import { useRole } from "@/components/RoleProvider";
import { StatusBadge } from "@/components/StatusBadge";
import { describeError, useToast } from "@/components/Toast";
import { UntrustedText } from "@/components/UntrustedText";
import { can, whoCan } from "@/lib/permissions";
import { toBstDateTime } from "@/lib/time";

function Unavailable({ err, what }: { err: unknown; what: string }) {
  return (
    <p className="text-sm text-slate-800">
      {notServed(err)
        ? `${what} is not on this API yet (agent and guardrails land with R7/R8).`
        : `Could not load ${what}: ${describeError(err).message}`}
    </p>
  );
}

/** Kill switch with a two-step confirm and a required reason (R15: every incident drops to L0). */
export function KillSwitch({ on }: { on: boolean }) {
  const { role } = useRole();
  const { showError } = useToast();
  const toggle = useKillSwitch();
  const allowed = can(role, "kill_switch");
  const [confirming, setConfirming] = useState(false);
  const [reason, setReason] = useState("");
  const next = !on;
  return (
    <section
      aria-label="Kill switch"
      className={`card flex flex-col gap-3 ${on ? "border-red-700 bg-red-50" : ""}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold text-slate-900">Kill switch</h2>
        <StatusBadge tone={on ? "bad" : "ok"}>
          {on ? "ON — every incident at L0" : "off"}
        </StatusBadge>
      </div>
      <p className="text-sm text-slate-700">
        Turning it on stops every agent within one step: nothing is executed
        automatically until it is turned off. The reason is recorded with your
        name.
      </p>
      {!confirming ? (
        <button
          type="button"
          className={
            next
              ? "self-start rounded-md bg-red-700 px-4 py-2 text-sm font-semibold text-white hover:bg-red-800 disabled:cursor-not-allowed disabled:opacity-50"
              : "btn-primary self-start"
          }
          disabled={!allowed}
          title={allowed ? undefined : whoCan("kill_switch")}
          onClick={() => setConfirming(true)}
        >
          {next ? "Turn the kill switch on…" : "Turn the kill switch off…"}
        </button>
      ) : (
        <div
          role="dialog"
          aria-label="Confirm kill switch"
          className="flex flex-col gap-2 rounded-md border border-red-700 bg-white p-3"
        >
          <p className="text-sm font-semibold text-red-900">
            {next
              ? "Stop every agent now?"
              : "Let agents act again (up to their autonomy level)?"}
          </p>
          <label className="flex flex-col gap-1 text-sm">
            <span className="label-caps">Reason</span>
            <input
              aria-label="Kill switch reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <div className="flex gap-2">
            <button
              type="button"
              className="rounded-md bg-red-700 px-4 py-2 text-sm font-semibold text-white hover:bg-red-800 disabled:opacity-50"
              disabled={reason.trim().length < 5 || toggle.isPending}
              onClick={() =>
                toggle.mutate(
                  { on: next, reason: reason.trim() },
                  {
                    onSuccess: () => {
                      setConfirming(false);
                      setReason("");
                    },
                    onError: showError,
                  },
                )
              }
            >
              {next ? "Yes, stop every agent" : "Yes, turn it off"}
            </button>
            <button
              type="button"
              className="rounded-md border border-slate-400 px-4 py-2 text-sm hover:bg-slate-100"
              onClick={() => setConfirming(false)}
            >
              Cancel
            </button>
          </div>
          {reason.trim().length < 5 && (
            <p className="text-xs text-slate-700">
              A reason of at least 5 characters is required.
            </p>
          )}
        </div>
      )}
      {!allowed && (
        <p className="text-sm text-slate-700">{whoCan("kill_switch")}</p>
      )}
    </section>
  );
}

/** The PUT body: only levels that changed are worth a reason, but the whole table is sent (idempotent). */
export function autonomyPayload(
  current: Autonomy,
  edits: Record<string, AutonomyLevel>,
  defaultLevel: AutonomyLevel,
  reason: string,
) {
  return {
    default: defaultLevel,
    per_action: { ...current.per_action, ...edits },
    reason: reason.trim(),
  };
}

export function AutonomyTable({ autonomy }: { autonomy: Autonomy }) {
  const { role } = useRole();
  const { showError } = useToast();
  const save = useSetAutonomy();
  const allowed = can(role, "change_autonomy");
  const [edits, setEdits] = useState<Record<string, AutonomyLevel>>({});
  const [defaultLevel, setDefault] = useState<AutonomyLevel>(autonomy.default);
  const [reason, setReason] = useState("");
  const changed =
    Object.entries(edits).filter(([a, l]) => autonomy.per_action[a] !== l)
      .length + (defaultLevel !== autonomy.default ? 1 : 0);

  const select = (
    label: string,
    value: AutonomyLevel,
    onChange: (l: AutonomyLevel) => void,
  ) => (
    <select
      aria-label={label}
      value={value}
      disabled={!allowed}
      onChange={(e) => onChange(e.target.value as AutonomyLevel)}
    >
      {AUTONOMY_LEVELS.map((l) => (
        <option key={l} value={l}>
          {l}
        </option>
      ))}
    </select>
  );

  return (
    <section className="card flex flex-col gap-3" aria-label="Autonomy">
      <h2 className="text-lg font-semibold text-slate-900">Autonomy levels</h2>
      <p className="text-sm text-slate-700">
        L0 observe · L1 propose, a human confirms each · L2 execute after a
        named human approves the exact action · L3 execute idempotent,
        reversible, allowlisted actions, then report. The model can never raise
        a level.
      </p>
      <label className="flex items-center gap-2 text-sm">
        <span className="label-caps">Default</span>
        {select("Default autonomy", defaultLevel, setDefault)}
      </label>
      <table className="w-full text-sm">
        <thead className="label-caps text-left">
          <tr>
            <th className="py-1">Action</th>
            <th>Level</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(autonomy.per_action).map(([action, level]) => (
            <tr key={action} className="row-hover border-t border-slate-200">
              <td className="py-1 font-mono">{action}</td>
              <td>
                {select(`Autonomy for ${action}`, edits[action] ?? level, (l) =>
                  setEdits((e) => ({ ...e, [action]: l })),
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex min-w-72 flex-1 flex-col gap-1 text-sm">
          <span className="label-caps">Reason</span>
          <input
            aria-label="Autonomy reason"
            value={reason}
            disabled={!allowed}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        <button
          type="button"
          className="btn-primary"
          disabled={
            !allowed ||
            changed === 0 ||
            reason.trim().length < 5 ||
            save.isPending
          }
          title={
            !allowed
              ? whoCan("change_autonomy")
              : changed === 0
                ? "Change a level first"
                : undefined
          }
          onClick={() =>
            save.mutate(
              autonomyPayload(autonomy, edits, defaultLevel, reason),
              {
                onSuccess: () => {
                  setEdits({});
                  setReason("");
                },
                onError: showError,
              },
            )
          }
        >
          Save {changed > 0 ? `${changed} change${changed > 1 ? "s" : ""}` : ""}
        </button>
      </div>
      {!allowed && (
        <p className="text-sm text-slate-700">{whoCan("change_autonomy")}</p>
      )}
    </section>
  );
}

export function AgentControls() {
  const autonomy = useAutonomy();
  const runs = useAgentRuns();
  const violations = useViolations();
  const injections = useInjections();
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-baseline justify-between">
        <h1 className="text-2xl font-semibold text-slate-900">Agent</h1>
        <p className="muted text-sm">
          Human controls over the bounded agent · times in BST
        </p>
      </div>
      {autonomy.data ? (
        <>
          <KillSwitch on={autonomy.data.kill_switch} />
          <AutonomyTable
            key={JSON.stringify(autonomy.data)}
            autonomy={autonomy.data}
          />
        </>
      ) : autonomy.isPending ? (
        <p className="text-sm text-slate-700">Loading…</p>
      ) : (
        <div className="card">
          <Unavailable
            err={autonomy.error}
            what="autonomy and the kill switch"
          />
        </div>
      )}

      <section className="card flex flex-col gap-2" aria-label="Agent runs">
        <h2 className="text-lg font-semibold text-slate-900">Agent runs</h2>
        {runs.data ? (
          runs.data.length === 0 ? (
            <p className="text-sm text-slate-700">No agent runs yet.</p>
          ) : (
            <ul className="text-sm">
              {runs.data.map((r) => (
                <li
                  key={r.id}
                  className="flex flex-wrap items-center gap-2 border-t border-slate-200 py-2 first:border-t-0"
                >
                  <span className="font-mono font-semibold">{r.id}</span>
                  <StatusBadge
                    tone={
                      r.status === "done"
                        ? "ok"
                        : r.status === "waiting_human"
                          ? "warn"
                          : r.status === "running"
                            ? "info"
                            : "bad"
                    }
                  >
                    {r.status}
                  </StatusBadge>
                  <Link
                    href={`/incidents/${encodeURIComponent(r.incident_id)}`}
                    className="font-mono text-emerald-800 hover:underline"
                  >
                    {r.incident_id}
                  </Link>
                  <span className="text-slate-700">
                    {r.steps} steps · {r.tool_calls} tool calls ·{" "}
                    {r.model ?? r.runtime}
                  </span>
                </li>
              ))}
            </ul>
          )
        ) : runs.isPending ? (
          <p className="text-sm text-slate-700">Loading…</p>
        ) : (
          <Unavailable err={runs.error} what="agent runs" />
        )}
      </section>

      <section
        className="card flex flex-col gap-2"
        aria-label="Guardrail rejections"
      >
        <h2 className="text-lg font-semibold text-slate-900">
          Guardrails — what was rejected, by which layer
        </h2>
        {violations.data ? (
          violations.data.length === 0 ? (
            <p className="text-sm text-slate-700">Nothing rejected yet.</p>
          ) : (
            <ul className="flex flex-col">
              {violations.data.map((v) => (
                <li
                  key={v.id}
                  className="flex flex-col gap-1 border-t border-slate-200 py-2 first:border-t-0"
                >
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <StatusBadge tone="bad">{v.layer}</StatusBadge>
                    <span className="font-mono">{v.guard}</span>
                    <span>{v.detail}</span>
                    <span className="text-xs text-slate-700">
                      {toBstDateTime(v.created_at)} · {v.agent_run_id ?? "—"}
                    </span>
                  </div>
                  {v.raw_excerpt && (
                    <UntrustedText source="Model output" text={v.raw_excerpt} />
                  )}
                </li>
              ))}
            </ul>
          )
        ) : violations.isPending ? (
          <p className="text-sm text-slate-700">Loading…</p>
        ) : (
          <Unavailable err={violations.error} what="guardrail rejections" />
        )}
      </section>

      <section
        className="card flex flex-col gap-2"
        aria-label="Injection attempts"
      >
        <h2 className="text-lg font-semibold text-slate-900">
          Prompt-injection attempts — flagged, never followed
        </h2>
        {injections.data ? (
          injections.data.length === 0 ? (
            <p className="text-sm text-slate-700">
              No injection attempts flagged.
            </p>
          ) : (
            <ul className="flex flex-col">
              {injections.data.map((f) => (
                <li
                  key={f.id}
                  className="flex flex-col gap-1 border-t border-slate-200 py-2 first:border-t-0"
                >
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="font-mono">{f.source_ref}</span>
                    <span className="text-slate-700">
                      {f.source_kind} · {f.run_id} ·{" "}
                      {toBstDateTime(f.created_at)}
                    </span>
                  </div>
                  <UntrustedText
                    source={f.source_kind}
                    text={f.excerpt}
                    flagged
                  />
                  <p className="text-xs text-slate-700">
                    matched: {f.patterns.join(" · ")}
                  </p>
                </li>
              ))}
            </ul>
          )
        ) : injections.isPending ? (
          <p className="text-sm text-slate-700">Loading…</p>
        ) : (
          <Unavailable err={injections.error} what="injection flags" />
        )}
      </section>
    </div>
  );
}
