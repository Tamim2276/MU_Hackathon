"use client";

import Link from "next/link";
import { useState } from "react";

import {
  useAnswerQuestion,
  useTakeOver,
  type GuardrailDecision,
  type Trajectory,
  type TrajectoryStep,
} from "@/api/agent";
import { useRole } from "@/components/RoleProvider";
import { StatusBadge, type Tone } from "@/components/StatusBadge";
import { useToast } from "@/components/Toast";
import { count } from "@/lib/format";
import { can, whoCan } from "@/lib/permissions";

export function verdictTone(v: GuardrailDecision["verdict"]): Tone {
  if (v === "allow") return "ok";
  if (v === "flag") return "warn";
  return "bad";
}

/** "3 of 12" with a bar; red at or above 90% of the budget. */
function Meter({
  label,
  used,
  max,
  unit = "",
}: {
  label: string;
  used: number;
  max?: number;
  unit?: string;
}) {
  const pctUsed = max ? Math.min(100, Math.round((used / max) * 100)) : 0;
  return (
    <div className="flex flex-col gap-1">
      <span className="label-caps">{label}</span>
      <span className="text-sm text-slate-900">
        {count(used)}
        {unit}
        {max ? ` of ${count(max)}${unit}` : ""}
      </span>
      {max ? (
        <progress
          aria-label={`${label} used`}
          max={100}
          value={pctUsed}
          className={`h-2 w-full ${pctUsed >= 90 ? "accent-red-700" : "accent-emerald-700"}`}
        />
      ) : null}
    </div>
  );
}

function StepCard({ step, runId }: { step: TrajectoryStep; runId: string }) {
  return (
    <div className="flex flex-col gap-3" aria-label={`Step ${step.step_no}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-lg font-semibold text-slate-900">
          Step {step.step_no}
        </span>
        <StatusBadge tone="info">agent: {step.agent}</StatusBadge>
        <span className="font-mono text-sm text-slate-700">
          node {step.node}
        </span>
        {step.tool && (
          <span className="font-mono text-sm text-slate-900">
            tool {step.tool}
          </span>
        )}
      </div>
      <dl className="grid grid-cols-[10rem_1fr] gap-x-3 gap-y-2 text-sm">
        <dt className="label-caps">Model</dt>
        <dd>
          {step.model ?? "code (no model)"}
          {step.fallback_from && (
            <span className="text-amber-900">
              {" "}
              · fallback from {step.fallback_from}
            </span>
          )}
        </dd>
        <dt className="label-caps">Arguments</dt>
        <dd>
          <code className="font-mono text-xs break-all">
            {JSON.stringify(step.arguments)}
          </code>
        </dd>
        <dt className="label-caps">Why</dt>
        <dd>{step.reasoning_summary || "—"}</dd>
        <dt className="label-caps">Result</dt>
        <dd>
          {step.result_summary || "—"}
          {step.result_refs.length > 0 && runId && (
            <span className="ml-2 inline-flex flex-wrap gap-2">
              {step.result_refs.map((ref) => (
                <Link
                  key={ref}
                  href={`/evidence/${encodeURIComponent(runId)}/${encodeURIComponent(ref)}`}
                  className="font-mono text-emerald-800 hover:underline"
                >
                  {ref}
                </Link>
              ))}
            </span>
          )}
        </dd>
        <dt className="label-caps">Cost</dt>
        <dd>
          {step.duration_ms} ms · {count(step.tokens_in)} tokens in ·{" "}
          {count(step.tokens_out)} out · input{" "}
          <span className="font-mono text-xs">{step.input_digest}</span>
        </dd>
      </dl>
      <table
        className="w-full text-sm"
        aria-label={`Guardrails at step ${step.step_no}`}
      >
        <thead className="label-caps text-left">
          <tr>
            <th className="py-1">Layer</th>
            <th>Guard</th>
            <th>Verdict</th>
            <th>Reason</th>
          </tr>
        </thead>
        <tbody>
          {step.guardrails.map((g, i) => (
            <tr
              key={`${g.layer}-${g.guard}-${i}`}
              className="border-t border-slate-200"
            >
              <td className="py-1">{g.layer}</td>
              <td className="font-mono">{g.guard}</td>
              <td>
                <StatusBadge tone={verdictTone(g.verdict)}>
                  {g.verdict}
                </StatusBadge>
              </td>
              <td>{g.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function QuestionBox({ trajectory }: { trajectory: Trajectory }) {
  const { role } = useRole();
  const { showError } = useToast();
  const q = trajectory.run.question;
  const answer = useAnswerQuestion(trajectory.run.incident_id, q?.id ?? "");
  const [text, setText] = useState("");
  if (!q) return null;
  const allowed = can(role, "confirm_attribution");
  return (
    <section
      className="rounded-md border border-amber-600 bg-amber-50 p-3"
      aria-label="Operator question"
    >
      <p className="text-sm text-amber-950">
        <span className="font-semibold">The agent asks one question: </span>
        {q.question}
      </p>
      {q.answer ? (
        <p className="mt-1 text-sm text-slate-900">Answered: {q.answer}</p>
      ) : (
        <div className="mt-2 flex flex-wrap gap-2">
          <input
            aria-label="Answer"
            className="min-w-72 flex-1"
            value={text}
            disabled={!allowed}
            onChange={(e) => setText(e.target.value)}
          />
          <button
            type="button"
            className="btn-primary"
            disabled={!allowed || text.trim().length < 2 || answer.isPending}
            title={allowed ? undefined : whoCan("confirm_attribution")}
            onClick={() =>
              answer.mutate({ answer: text.trim() }, { onError: showError })
            }
          >
            Answer
          </button>
        </div>
      )}
    </section>
  );
}

/** `evidenceRunId`: the replay run the incident belongs to, so result refs open the evidence viewer. */
export function TrajectoryPlayer({
  trajectory,
  evidenceRunId,
}: {
  trajectory: Trajectory;
  evidenceRunId?: string;
}) {
  const { role } = useRole();
  const { showError } = useToast();
  const steps = [...trajectory.steps].sort((a, b) => a.step_no - b.step_no);
  const [index, setIndex] = useState(0);
  const takeOver = useTakeOver(trajectory.run.id);
  const run = trajectory.run;
  const budget = run.budget;
  const step = steps[Math.min(index, steps.length - 1)];
  const allowedTakeOver = can(role, "approve_action");
  const running = ["running", "waiting_human"].includes(run.status);

  return (
    <div className="flex flex-col gap-4">
      <section className="card flex flex-col gap-3" aria-label="Agent run">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-mono text-lg font-semibold text-slate-900">
              {run.id}
            </h2>
            <StatusBadge
              tone={
                run.status === "done"
                  ? "ok"
                  : run.status === "waiting_human"
                    ? "warn"
                    : run.status === "running"
                      ? "info"
                      : "bad"
              }
            >
              {run.status}
            </StatusBadge>
            <span className="text-sm text-slate-700">
              {run.runtime}
              {run.model ? ` · ${run.model}` : ""}
              {run.autonomy_level ? ` · autonomy ${run.autonomy_level}` : ""}
            </span>
          </div>
          {running && (
            <button
              type="button"
              className="rounded-md border border-red-700 bg-white px-4 py-2 text-sm font-medium text-red-800 hover:bg-red-50 disabled:cursor-not-allowed"
              disabled={!allowedTakeOver || takeOver.isPending}
              title={
                allowedTakeOver
                  ? "The agent stops; you own the incident"
                  : whoCan("approve_action")
              }
              onClick={() =>
                takeOver.mutate(
                  { reason: "operator took over" },
                  { onError: showError },
                )
              }
            >
              Take over
            </button>
          )}
        </div>
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <Meter label="Steps" used={run.steps} max={budget?.max_agent_steps} />
          <Meter
            label="Tool calls"
            used={run.tool_calls}
            max={budget?.max_tool_calls}
          />
          <Meter
            label="Tokens"
            used={run.tokens_in + run.tokens_out}
            max={budget?.max_tokens}
          />
          <Meter
            label="Wall time"
            used={Math.round(run.wall_ms / 1000)}
            max={budget?.max_wall_clock_seconds}
            unit=" s"
          />
        </div>
        {run.stop_reason && (
          <p className="text-sm text-red-800">Stopped: {run.stop_reason}</p>
        )}
      </section>

      <QuestionBox trajectory={trajectory} />

      <section className="card flex flex-col gap-3" aria-label="Trajectory">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold text-slate-900">
            Trajectory — every step, replayable
          </h2>
          <div className="flex items-center gap-2">
            <button
              type="button"
              className="rounded-md border border-slate-400 px-3 py-1 text-sm hover:bg-slate-100 disabled:opacity-50"
              disabled={index === 0}
              onClick={() => setIndex(0)}
            >
              First
            </button>
            <button
              type="button"
              className="rounded-md border border-slate-400 px-3 py-1 text-sm hover:bg-slate-100 disabled:opacity-50"
              disabled={index === 0}
              onClick={() => setIndex((i) => i - 1)}
            >
              Previous
            </button>
            <span className="text-sm text-slate-800" aria-live="polite">
              {steps.length ? `${index + 1} / ${steps.length}` : "0 / 0"}
            </span>
            <button
              type="button"
              className="rounded-md border border-slate-400 px-3 py-1 text-sm hover:bg-slate-100 disabled:opacity-50"
              disabled={index >= steps.length - 1}
              onClick={() => setIndex((i) => i + 1)}
            >
              Next
            </button>
            <button
              type="button"
              className="rounded-md border border-slate-400 px-3 py-1 text-sm hover:bg-slate-100 disabled:opacity-50"
              disabled={index >= steps.length - 1}
              onClick={() => setIndex(steps.length - 1)}
            >
              Last
            </button>
          </div>
        </div>
        {step ? (
          <StepCard step={step} runId={evidenceRunId ?? ""} />
        ) : (
          <p className="text-sm text-slate-700">No steps yet.</p>
        )}
      </section>

      <section
        className="card flex flex-col gap-2"
        aria-label="Supervisor decisions"
      >
        <h2 className="text-lg font-semibold text-slate-900">
          Supervisor — AI suggests, code allows
        </h2>
        {trajectory.route_decisions.length === 0 ? (
          <p className="text-sm text-slate-700">
            No routing decisions recorded.
          </p>
        ) : (
          <ul className="flex flex-col">
            {trajectory.route_decisions.map((d) => (
              <li
                key={d.step_no}
                className={`flex flex-wrap items-center gap-2 border-t border-slate-200 py-2 text-sm first:border-t-0 ${d.allowed ? "" : "rounded bg-red-50 px-2 text-red-900"}`}
              >
                <span className="text-slate-700">step {d.step_no}</span>
                <span className="font-mono">{d.situation}</span>
                <span>
                  suggested{" "}
                  <span className="font-mono">
                    {d.suggested ?? "— (code only)"}
                  </span>{" "}
                  → chosen{" "}
                  <span className="font-mono font-semibold">{d.chosen}</span>
                </span>
                <StatusBadge tone={d.allowed ? "ok" : "bad"}>
                  {d.allowed ? "allowed" : "rejected"}
                </StatusBadge>
                <span>{d.reason}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
