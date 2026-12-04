"use client";

import Link from "next/link";
import { useState } from "react";

import { useChangeSeverity, useHistory } from "@/api/hooks";
import {
  SEVERITIES,
  type Impact,
  type IncidentDetail,
  type Severity,
} from "@/api/types";
import { useRole } from "@/components/RoleProvider";
import { StatusBadge } from "@/components/StatusBadge";
import { describeError, useToast } from "@/components/Toast";
import { count, pct } from "@/lib/format";
import {
  buildSeverityPatch,
  latestImpact,
  severityChanges,
} from "@/lib/impact";
import { severityTone } from "@/lib/incidents";
import { can, whoCan } from "@/lib/permissions";
import { toBstDateTime } from "@/lib/time";

function Card({
  title,
  children,
  label,
}: {
  title: string;
  children: React.ReactNode;
  label?: string;
}) {
  return (
    <section className="card flex flex-col gap-3" aria-label={label ?? title}>
      <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
      {children}
    </section>
  );
}

function Num({
  label,
  value,
  sub,
}: {
  label: string;
  value: string;
  sub?: string;
}) {
  return (
    <div className="flex flex-col gap-1">
      <span className="label-caps">{label}</span>
      <span className="text-xl font-semibold text-slate-900">{value}</span>
      {sub && <span className="text-xs text-slate-700">{sub}</span>}
    </div>
  );
}

function Chips({ label, items }: { label: string; items: string[] }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="label-caps">
        {label} ({items.length})
      </span>
      {items.length === 0 ? (
        <span className="text-sm text-slate-700">none</span>
      ) : (
        <span className="flex flex-wrap gap-1">
          {items.map((i) => (
            <span
              key={i}
              className="rounded border border-slate-400 bg-slate-50 px-2 py-0.5 font-mono text-xs text-slate-900"
            >
              {i}
            </span>
          ))}
        </span>
      )}
    </div>
  );
}

/** Multiplier with "×" (1.08 → "1.08×"); keeps two decimals so 1.08 does not read as 1.1. */
export function times(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "no data";
  return `${v.toLocaleString("en-US", { maximumFractionDigits: 2 })}×`;
}

export function UserVsInternal({ impact }: { impact: Impact }) {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Card title="What users saw" label="User-visible">
        <div className="grid grid-cols-3 gap-3">
          <Num label="Requests" value={count(impact.user_visible_requests)} />
          <Num label="Failed" value={count(impact.user_visible_errors)} />
          <Num label="Error rate" value={pct(impact.user_visible_rate)} />
        </div>
        <p className="text-xs text-slate-700">
          One count per user request, after the SLI exclusions.
        </p>
      </Card>
      <Card title="What the mesh did internally" label="Internal">
        <div className="grid grid-cols-3 gap-3">
          <Num label="Attempts" value={count(impact.attempts)} />
          <Num label="Failed attempts" value={count(impact.failed_attempts)} />
          <Num
            label="Internal rate"
            value={pct(impact.internal_rate)}
            sub="failed attempts ÷ user requests"
          />
        </div>
        <p className="text-xs text-slate-700">
          Every attempt, retries included.
        </p>
      </Card>
    </div>
  );
}

export function AmplificationCard({
  impact,
  runId,
}: {
  impact: Impact;
  runId: string;
}) {
  const a = impact.amplification;
  return (
    <Card title="Retry amplification (both readings)" label="Amplification">
      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-md border border-slate-300 p-3">
          <h3 className="label-caps mb-2">Part I reading</h3>
          <Num
            label="Internal ÷ user-visible failure rate"
            value={times(a.part1_factor)}
          />
        </div>
        <div className="rounded-md border border-slate-300 p-3">
          <h3 className="label-caps mb-2">Corrected reading (Section 17)</h3>
          <div className="grid grid-cols-3 gap-3">
            <Num
              label="Failed attempt rate"
              value={pct(a.failed_attempt_rate)}
            />
            <Num
              label="Attempts per failed request"
              value={
                a.attempts_per_failed_request === null
                  ? "no data"
                  : count(a.attempts_per_failed_request)
              }
            />
            <Num
              label="Load amplification"
              value={times(a.load_amplification)}
            />
          </div>
        </div>
      </div>
      <p className="text-sm text-slate-800">
        <span className="font-semibold">Counters: </span>
        upstream_rq_total {count(a.rq_total)} · upstream_rq_retry{" "}
        {count(a.rq_retry)}
        {impact.counters.length > 0 && " · "}
        {impact.counters.map((ref, n) => (
          <span key={ref}>
            {n > 0 && ", "}
            <Link
              href={`/evidence/${encodeURIComponent(runId)}/${encodeURIComponent(ref)}`}
              className="font-mono text-emerald-800 hover:underline"
            >
              {ref}
            </Link>
          </span>
        ))}
      </p>
      <p className="text-sm text-slate-700">
        <span className="font-semibold">Method: </span>
        {a.method}
      </p>
    </Card>
  );
}

export function BlastRadiusCard({ impact }: { impact: Impact }) {
  const r = impact.radius;
  const excluded = Object.entries(impact.excluded);
  return (
    <Card title="Blast radius" label="Blast radius">
      <p className="text-sm text-slate-700">
        Only what is measured as failing. Never widened by namespace, team or
        dependency.
      </p>
      <div className="grid gap-4 md:grid-cols-3">
        <Chips label="Services" items={r.services} />
        <Chips label="Routes" items={r.routes} />
        <Chips label="Pods" items={r.pods} />
        <Chips label="Merchants" items={r.merchants} />
        <Chips label="Other callers" items={r.callers} />
      </div>
      {r.off_edge.length > 0 && (
        <div className="rounded-md border border-sky-700 bg-sky-50 p-3 text-sm text-sky-950">
          <p className="mb-1 font-semibold">
            Failing, but off the user path — reported, not counted in the radius
            or the severity
          </p>
          <Chips label="Off-path services" items={r.off_edge} />
        </div>
      )}
      {excluded.length > 0 && (
        <p className="text-sm text-slate-800">
          <span className="font-semibold">Left out by SLI rules: </span>
          {excluded.map(([rule, n]) => `${rule} ${count(n)}`).join(" · ")}
        </p>
      )}
    </Card>
  );
}

export function SeverityCard({
  incident,
  assessedLevel,
  reason,
  at,
  actor,
}: {
  incident: IncidentDetail;
  assessedLevel: string | null;
  reason: string;
  at: string | null;
  actor: string | null;
}) {
  const { role } = useRole();
  const { showError } = useToast();
  const change = useChangeSeverity(incident.id);
  const allowed = can(role, "change_severity");
  const [level, setLevel] = useState("");
  const [why, setWhy] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const submit = () => {
    const built = buildSeverityPatch(level, why, incident.severity);
    if ("error" in built) return setError(built.error);
    setError(null);
    change.mutate(built.body, {
      onSuccess: () => {
        setDone(`Severity changed to ${built.body.severity}`);
        setWhy("");
      },
      onError: showError,
    });
  };

  return (
    <Card title="Severity" label="Severity">
      <div className="flex flex-wrap items-center gap-2">
        <span className="label-caps">Measured</span>
        <StatusBadge tone={severityTone(assessedLevel as Severity | null)}>
          {assessedLevel ?? "not assessed"}
        </StatusBadge>
        {incident.severity !== assessedLevel && (
          <>
            <span className="label-caps">Now</span>
            <StatusBadge tone={severityTone(incident.severity)}>
              {incident.severity ?? "none"}
            </StatusBadge>
            <span className="text-sm text-slate-700">
              (changed by a person since)
            </span>
          </>
        )}
      </div>
      <p className="text-slate-900">
        <span className="font-semibold">Reason: </span>
        {reason || "—"}
      </p>
      {at && (
        <p className="text-xs text-slate-700">
          Assessed {toBstDateTime(at)} by {actor}. Severity comes from measured
          impact only — never from the number of alerts or reports.
        </p>
      )}
      <div className="flex flex-wrap items-end gap-3 border-t border-slate-200 pt-3">
        <label className="flex flex-col gap-1 text-sm">
          <span className="label-caps">Change severity</span>
          <select
            aria-label="New severity"
            value={level}
            disabled={!allowed}
            onChange={(e) => setLevel(e.target.value)}
          >
            <option value="">Choose…</option>
            {SEVERITIES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
        <label className="flex min-w-72 flex-1 flex-col gap-1 text-sm">
          <span className="label-caps">Reason</span>
          <input
            aria-label="Severity reason"
            value={why}
            disabled={!allowed}
            onChange={(e) => setWhy(e.target.value)}
          />
        </label>
        <button
          type="button"
          className="btn-primary"
          disabled={!allowed || change.isPending}
          title={allowed ? undefined : whoCan("change_severity")}
          onClick={submit}
        >
          {change.isPending ? "Saving…" : "Change severity"}
        </button>
      </div>
      {!allowed && (
        <p className="text-sm text-slate-700">{whoCan("change_severity")}</p>
      )}
      {error && (
        <p role="alert" className="text-sm text-red-800">
          {error}
        </p>
      )}
      {done && (
        <p role="status" className="text-sm font-semibold text-emerald-800">
          {done}
        </p>
      )}
    </Card>
  );
}

export function ImpactTab({ incident }: { incident: IncidentDetail }) {
  const q = useHistory(incident.id);
  if (q.isPending)
    return <p className="text-sm text-slate-700">Loading impact…</p>;
  if (!q.data)
    return (
      <p role="alert" className="text-sm text-red-800">
        Could not load the history: {describeError(q.error).message}
      </p>
    );
  const assessed = latestImpact(q.data);
  const overrides = severityChanges(q.data);
  return (
    <div className="flex flex-col gap-4">
      <SeverityCard
        incident={incident}
        assessedLevel={assessed?.level ?? null}
        reason={assessed?.reason ?? incident.severity_reason ?? ""}
        at={assessed?.at ?? null}
        actor={assessed?.actor ?? null}
      />
      {overrides.length > 0 && (
        <Card title="Severity changes by people">
          <ul className="text-sm text-slate-900">
            {overrides.map((e) => (
              <li key={e.id}>
                {toBstDateTime(e.at)} · {e.actor} ({e.role}) ·{" "}
                {String(e.before?.severity ?? "—")} →{" "}
                {String(e.after?.severity ?? "—")} · {e.note}
              </li>
            ))}
          </ul>
        </Card>
      )}
      {assessed ? (
        <>
          <UserVsInternal impact={assessed.impact} />
          <AmplificationCard impact={assessed.impact} runId={incident.run_id} />
          <BlastRadiusCard impact={assessed.impact} />
        </>
      ) : (
        <p className="card text-sm text-slate-800">
          Impact has not been assessed yet — it is measured after the cause is
          attributed.
        </p>
      )}
    </div>
  );
}
