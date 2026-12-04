"use client";

import { useState } from "react";

import {
  useDecideApproval,
  useExecuteAction,
  useExecutions,
  useIncidentAttribution,
  usePlans,
  useProposePlan,
  useProposePlanFromCause,
} from "@/api/hooks";
import type {
  Execution,
  IncidentDetail,
  Plan,
  PlannedAction,
} from "@/api/types";
import { useRole } from "@/components/RoleProvider";
import { StatusBadge } from "@/components/StatusBadge";
import { describeError, useToast } from "@/components/Toast";
import { can, whoCan } from "@/lib/permissions";
import {
  MECHANISMS,
  decisionWord,
  newIdempotencyKey,
  planCreateFrom,
  reversibleText,
  suggestMechanism,
  verdictTone,
  type Mechanism,
} from "@/lib/plans";
import { toBstDateTime } from "@/lib/time";

function Card({
  title,
  children,
  label,
}: {
  title: React.ReactNode;
  children: React.ReactNode;
  label: string;
}) {
  return (
    <section className="card flex flex-col gap-3" aria-label={label}>
      <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
      {children}
    </section>
  );
}

function Chip({ children }: { children: React.ReactNode }) {
  return (
    <span className="rounded border border-slate-400 bg-slate-50 px-2 py-0.5 text-xs text-slate-900">
      {children}
    </span>
  );
}

/** The newest plan version (an edit creates a new version; older ones stay for the record). */
export function latestPlan(plans: Plan[]): Plan | undefined {
  return [...plans]
    .sort((a, b) => a.version - b.version || a.id.localeCompare(b.id))
    .at(-1);
}

/** The action that runs first: lowest order on the ladder. */
export function primaryAction(plan: Plan): PlannedAction | undefined {
  return [...plan.actions].sort((a, b) => a.order - b.order)[0];
}

function value(v: unknown): string {
  if (v === null || v === undefined) return "—";
  return typeof v === "string" ? v : JSON.stringify(v);
}

export function SafetyChainTable({ action }: { action: PlannedAction }) {
  return (
    <table
      className="w-full text-sm"
      aria-label={`Safety chain for ${action.id}`}
    >
      <thead className="label-caps text-left">
        <tr>
          <th className="w-8 py-2">#</th>
          <th>Guard</th>
          <th>Verdict</th>
          <th>Reason</th>
        </tr>
      </thead>
      <tbody>
        {action.verdicts.map((v, n) => (
          <tr key={v.guard} className="row-hover border-t border-slate-200">
            <td className="py-2 text-slate-700">{n + 1}</td>
            <td className="font-mono">{v.guard}</td>
            <td>
              <StatusBadge tone={verdictTone(v.outcome)}>
                {v.outcome}
              </StatusBadge>
            </td>
            <td className="text-slate-900">{v.reason}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ProposePlan({ incident }: { incident: IncidentDetail }) {
  const { role } = useRole();
  const { showError } = useToast();
  const attribution = useIncidentAttribution(incident.id);
  const fromCause = useProposePlanFromCause(incident.id);
  const manual = useProposePlan(incident.id);
  const allowed = can(role, "approve_action");
  const [mechanism, setMechanism] = useState<Mechanism | "">("");
  const [adapter, setAdapter] = useState<"simulated_cluster" | "git_pr">(
    "simulated_cluster",
  );

  if (incident.status !== "ATTRIBUTED")
    return (
      <p className="card text-sm text-slate-800">
        No plan yet. A plan is proposed once the cause is attributed — the
        incident is <span className="font-semibold">{incident.status}</span>.
        {incident.status === "NEEDS_REVIEW" &&
          " Confirm or correct the cause on the Cause tab first."}
      </p>
    );
  const a = attribution.data;
  if (!a) return <p className="text-sm text-slate-700">Loading the cause…</p>;
  const pr = a.plan_request;
  const chosen =
    mechanism ||
    (pr?.mechanism as Mechanism | undefined) ||
    suggestMechanism(a);
  const body = planCreateFrom(a, chosen, adapter);
  const busy = fromCause.isPending || manual.isPending;
  const gate = {
    disabled: !allowed || busy,
    title: allowed ? undefined : whoCan("approve_action"),
  };

  return (
    <Card title="Propose a recovery plan" label="Propose plan">
      <p className="text-sm text-slate-700">
        The planner turns the cause into actions on the recovery ladder (least
        invasive first) and runs every action through the safety chain. Nothing
        executes from here.
      </p>
      <p className="text-sm text-slate-900">
        <span className="font-semibold">From the cause: </span>
        {pr ? (
          <>
            mechanism <span className="font-mono">{pr.mechanism}</span> on{" "}
            <span className="font-mono">{pr.target}</span>
          </>
        ) : (
          <>no plan request recorded — choose the mechanism below</>
        )}
      </p>
      <div className="flex flex-wrap items-end gap-4">
        <label className="flex flex-col gap-1 text-sm">
          <span className="label-caps">Remediation path</span>
          <select
            aria-label="Remediation path"
            value={adapter}
            onChange={(e) => setAdapter(e.target.value as typeof adapter)}
          >
            <option value="simulated_cluster">
              simulated cluster (live edit)
            </option>
            <option value="git_pr">Git pull request</option>
          </select>
        </label>
        {pr && (
          <button
            type="button"
            className="btn-primary"
            {...gate}
            onClick={() =>
              fromCause.mutate(
                { remediation_adapter: adapter },
                { onError: showError },
              )
            }
          >
            {fromCause.isPending ? "Proposing…" : "Propose plan from the cause"}
          </button>
        )}
      </div>
      <details className="text-sm" open={!pr}>
        <summary className="cursor-pointer text-slate-800">
          Choose the mechanism yourself
        </summary>
        <div className="mt-3 flex flex-col gap-3">
          <label className="flex flex-col gap-1">
            <span className="label-caps">Mechanism</span>
            <select
              aria-label="Mechanism"
              value={chosen}
              onChange={(e) => setMechanism(e.target.value as Mechanism)}
            >
              {MECHANISMS.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </label>
          <p className="text-slate-900">
            <span className="font-semibold">Target: </span>
            <span className="font-mono">{body.target || "—"}</span>
            {body.changes.length > 0 && (
              <span className="text-slate-700">
                {" "}
                ·{" "}
                {body.changes
                  .map((c) => `${c.field} ${c.previous}→${c.current}`)
                  .join(", ")}
              </span>
            )}
          </p>
          <button
            type="button"
            className="btn-primary self-start"
            {...gate}
            onClick={() => manual.mutate(body, { onError: showError })}
          >
            {manual.isPending ? "Proposing…" : "Propose plan"}
          </button>
        </div>
      </details>
      {!allowed && (
        <p className="text-sm text-slate-700">{whoCan("approve_action")}</p>
      )}
    </Card>
  );
}

function ApprovalBox({
  incident,
  plan,
  action,
}: {
  incident: IncidentDetail;
  plan: Plan;
  action: PlannedAction;
}) {
  const { role } = useRole();
  const { showError } = useToast();
  const decide = useDecideApproval(incident.id);
  const allowed = can(role, "approve_action");
  const [rationale, setRationale] = useState("");
  const [error, setError] = useState<string | null>(null);

  const send = (decision: "approved" | "rejected" | "escalated") => {
    if (decision !== "approved" && rationale.trim().length < 5)
      return setError(
        "Say why (at least 5 characters) — it goes into the history.",
      );
    setError(null);
    decide.mutate(
      {
        plan_id: plan.id,
        action_id: action.id,
        decision,
        args_hash: action.args_hash,
        rationale: rationale.trim(),
      },
      { onError: showError },
    );
  };
  const btn =
    "rounded-md border px-4 py-2 text-sm font-medium transition-colors disabled:cursor-not-allowed";
  return (
    <div className="flex flex-col gap-2 rounded-md border border-amber-600 bg-amber-50 p-3">
      <p className="text-sm text-amber-950">
        <span className="font-semibold">Waiting for a named human.</span> You
        approve exactly this action with these arguments (hash{" "}
        <span className="font-mono">{action.args_hash}</span>), as{" "}
        <span className="font-semibold">{role}</span>.
      </p>
      <label className="flex flex-col gap-1 text-sm">
        <span className="label-caps">
          Rationale (required to reject or escalate)
        </span>
        <input
          aria-label="Approval rationale"
          value={rationale}
          disabled={!allowed}
          onChange={(e) => setRationale(e.target.value)}
        />
      </label>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="btn-primary"
          disabled={!allowed || decide.isPending}
          title={allowed ? undefined : whoCan("approve_action")}
          onClick={() => send("approved")}
        >
          Approve
        </button>
        <button
          type="button"
          className={`${btn} border-slate-400 bg-white hover:bg-slate-100`}
          disabled={!allowed || decide.isPending}
          onClick={() => send("rejected")}
        >
          Reject
        </button>
        <button
          type="button"
          className={`${btn} border-red-700 bg-white text-red-800 hover:bg-red-50`}
          disabled={!allowed || decide.isPending}
          onClick={() => send("escalated")}
        >
          Escalate
        </button>
      </div>
      {!allowed && (
        <p className="text-sm text-slate-700">{whoCan("approve_action")}</p>
      )}
      {error && (
        <p role="alert" className="text-sm text-red-800">
          {error}
        </p>
      )}
    </div>
  );
}

/** Result line of the last Execute / Send again press: 202 = queued, 200 = replay recorded. */
export function executeResultText(status: number, executionId: string): string {
  return status === 200
    ? `Replay recorded — same key, no second effect (still ${executionId}).`
    : `Queued ${executionId}. The worker applies it; this page updates by itself.`;
}

export function ActionsPanel({
  incident,
  action,
  executions,
}: {
  incident: IncidentDetail;
  action: PlannedAction;
  executions: Execution[];
}) {
  const { role } = useRole();
  const { showError } = useToast();
  const execute = useExecuteAction(incident.id);
  const allowed = can(role, "execute_action");
  const existing = executions.find((e) => e.action_id === action.id);
  const [key, setKey] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const usedKey = key ?? existing?.idempotency_key ?? null;
  const canRun = incident.status === "EXECUTING" || !!existing;

  const run = (k: string) => {
    setKey(k);
    execute.mutate(
      { actionId: action.id, key: k },
      {
        onSuccess: ({ status, body }) =>
          setResult(executeResultText(status, body.execution_id)),
        onError: showError,
      },
    );
  };

  return (
    <div className="flex flex-col gap-2 rounded-md border border-slate-300 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          className="btn-primary"
          disabled={!allowed || !canRun || !!usedKey || execute.isPending}
          title={
            !allowed
              ? whoCan("execute_action")
              : !canRun
                ? `Incident is ${incident.status}; approve first`
                : undefined
          }
          onClick={() => run(newIdempotencyKey())}
        >
          Execute
        </button>
        <button
          type="button"
          className="rounded-md border border-slate-400 px-4 py-2 text-sm font-medium hover:bg-slate-100 disabled:cursor-not-allowed"
          disabled={!allowed || !usedKey || execute.isPending}
          title={
            usedKey
              ? "Send the same request with the same key"
              : "Execute first"
          }
          onClick={() => usedKey && run(usedKey)}
        >
          Send again (same key)
        </button>
        {usedKey && (
          <span className="text-sm text-slate-800">
            Idempotency-Key <span className="font-mono">{usedKey}</span>
          </span>
        )}
      </div>
      {!allowed && (
        <p className="text-sm text-slate-700">{whoCan("execute_action")}</p>
      )}
      {allowed && !canRun && (
        <p className="text-sm text-slate-700">
          Execute unlocks when the incident is EXECUTING (after approval).
        </p>
      )}
      {result && (
        <p role="status" className="text-sm font-semibold text-emerald-800">
          {result}
        </p>
      )}
    </div>
  );
}

export function ExecutionsTable({ executions }: { executions: Execution[] }) {
  if (executions.length === 0)
    return <p className="text-sm text-slate-700">Nothing executed yet.</p>;
  return (
    <table className="w-full text-sm" aria-label="Executions">
      <thead className="label-caps text-left">
        <tr className="[&>th]:pr-4">
          <th className="py-2">Execution</th>
          <th>Action</th>
          <th>Status</th>
          <th>Before → after</th>
          <th>Key</th>
          <th>Applied</th>
        </tr>
      </thead>
      <tbody>
        {executions.map((e) => (
          <tr
            key={e.id}
            className="row-hover border-t border-slate-200 align-top"
          >
            <td className="py-2 font-mono">{e.id}</td>
            <td className="font-mono">{e.action_id}</td>
            <td>
              <StatusBadge
                tone={
                  e.status === "applied"
                    ? "ok"
                    : e.status === "queued"
                      ? "info"
                      : "bad"
                }
              >
                {e.status}
              </StatusBadge>
              {e.error && <p className="text-xs text-red-800">{e.error}</p>}
            </td>
            <td className="font-mono text-xs">
              {value(e.before_value)} → {value(e.after_value)}
            </td>
            <td className="font-mono text-xs">{e.idempotency_key}</td>
            <td>{toBstDateTime(e.applied_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ActionCard({
  incident,
  plan,
  action,
  executions,
}: {
  incident: IncidentDetail;
  plan: Plan;
  action: PlannedAction;
  executions: Execution[];
}) {
  const awaiting =
    plan.status === "awaiting_approval" && action.decision === "hold";
  const runnable =
    action.decision === "allow" ||
    plan.status === "approved" ||
    executions.some((e) => e.action_id === action.id);
  const isPrimary = primaryAction(plan)?.id === action.id;
  return (
    <section
      className="card flex flex-col gap-3"
      aria-label={`Action ${action.id}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-lg font-semibold text-slate-900">
          {action.order}. {action.type}
        </span>
        <StatusBadge tone="info">
          ladder: {action.ladder_level ?? "—"}
        </StatusBadge>
        <StatusBadge tone={verdictTone(action.decision)}>
          {decisionWord(action.decision)}
        </StatusBadge>
        <span className="font-mono text-sm text-slate-700">{action.id}</span>
      </div>
      <p className="text-sm text-slate-900">
        <span className="font-semibold">Target: </span>
        <span className="font-mono">{action.target}</span>
      </p>
      {Object.keys(action.params).length > 0 && (
        <code className="block overflow-x-auto rounded bg-slate-100 px-2 py-1 font-mono text-xs text-slate-800">
          {JSON.stringify(action.params)}
        </code>
      )}
      <div className="flex flex-wrap gap-2">
        <Chip>{action.idempotency_class}</Chip>
        <Chip>{reversibleText(action.reversible)}</Chip>
        <Chip>blast radius: {action.blast_radius}</Chip>
        <Chip>needs autonomy {action.required_autonomy ?? "—"}</Chip>
        <Chip>
          {action.out_of_band
            ? "out of band (live edit)"
            : "through Git / in band"}
        </Chip>
      </div>
      <p className="text-xs text-slate-700">Undo: {action.reversibility}</p>
      {action.verdicts.every((v) => v.outcome === "pass") ? (
        <details className="text-sm">
          <summary className="cursor-pointer text-slate-800">
            Safety chain: all {action.verdicts.length} guards pass — show
            details
          </summary>
          <SafetyChainTable action={action} />
        </details>
      ) : (
        <>
          <h3 className="label-caps">
            Safety chain — every guard runs, in order
          </h3>
          <SafetyChainTable action={action} />
        </>
      )}
      {awaiting && (
        <ApprovalBox incident={incident} plan={plan} action={action} />
      )}
      {isPrimary && runnable && action.decision !== "refuse" && (
        <ActionsPanel
          incident={incident}
          action={action}
          executions={executions}
        />
      )}
    </section>
  );
}

export function PlanTab({ incident }: { incident: IncidentDetail }) {
  const plans = usePlans(incident.id);
  const executions = useExecutions(incident.id);
  if (plans.isPending)
    return <p className="text-sm text-slate-700">Loading plan…</p>;
  if (!plans.data)
    return (
      <p role="alert" className="text-sm text-red-800">
        Could not load plans: {describeError(plans.error).message}
      </p>
    );
  const plan = latestPlan(plans.data);
  if (!plan) return <ProposePlan incident={incident} />;
  const ex = executions.data ?? [];
  const ordered = [...plan.actions].sort((a, b) => a.order - b.order);
  return (
    <div className="flex flex-col gap-4">
      <Card
        label="Plan"
        title={
          <span className="flex flex-wrap items-center gap-2">
            Plan <span className="font-mono">{plan.id}</span> v{plan.version}
            <StatusBadge
              tone={
                plan.status === "refused" || plan.status === "escalated"
                  ? "bad"
                  : plan.status === "awaiting_approval"
                    ? "warn"
                    : plan.status === "approved"
                      ? "ok"
                      : "info"
              }
            >
              {plan.status}
            </StatusBadge>
          </span>
        }
      >
        <p className="text-sm text-slate-800">
          Proposed by {plan.created_by} at {toBstDateTime(plan.created_at)}.
          Actions run least invasive first.
          {plan.edited_from && ` Edited from ${plan.edited_from}.`}
        </p>
        {plan.rationale && (
          <p className="text-sm text-slate-900">{plan.rationale}</p>
        )}
        {plan.status === "refused" && (
          <p
            role="status"
            className="rounded-md border border-red-700 bg-red-50 p-3 text-sm text-red-900"
          >
            A guard refused the first action, so the incident was escalated. The
            refusing guard and its reason are in the safety chain below.
          </p>
        )}
      </Card>
      {ordered.map((a) => (
        <ActionCard
          key={a.id}
          incident={incident}
          plan={plan}
          action={a}
          executions={ex}
        />
      ))}
      <Card title="Executions" label="Executions list">
        <ExecutionsTable executions={ex} />
      </Card>
    </div>
  );
}
