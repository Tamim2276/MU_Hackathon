"use client";

import { useAlerts, useSystemStatus } from "@/api/hooks";
import type { AlertDetail, AlertEpisode, SystemStatus } from "@/api/types";
import { StatusBadge, type Tone } from "@/components/StatusBadge";
import { describeError } from "@/components/Toast";
import { count, pct } from "@/lib/format";
import { toBstDateTime } from "@/lib/time";

export function alertTone(state: AlertDetail["state"]): Tone {
  if (state === "firing") return "bad";
  if (state === "resolved") return "ok";
  return "unknown";
}

function Fact({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="label-caps">{label}</dt>
      <dd className="text-sm text-slate-900">{children}</dd>
    </div>
  );
}

function seconds(v: number | null | undefined): string {
  return v === null || v === undefined ? "no data" : `${v} s`;
}

export function StatusCard({ s }: { s: SystemStatus }) {
  const slo = s.self_slo;
  const worker = s.worker;
  return (
    <section className="card flex flex-col gap-4" aria-label="Platform status">
      <h2 className="text-lg font-semibold text-slate-900">Platform status</h2>
      <dl className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Fact label="Answered by">
          instance <span className="font-mono">{s.instance_id}</span> · v
          {s.app_version}
        </Fact>
        <Fact label="Audit store">
          <StatusBadge
            tone={
              s.read_only ? "bad" : s.event_store_writable ? "ok" : "unknown"
            }
          >
            {s.read_only
              ? "READ-ONLY"
              : s.event_store_writable
                ? "writable"
                : "unknown"}
          </StatusBadge>
          {s.read_only_reason && (
            <span className="ml-2 text-xs text-red-800">
              {s.read_only_reason}
            </span>
          )}
        </Fact>
        <Fact label="Worker heartbeat">
          <StatusBadge
            tone={
              worker?.healthy === true
                ? "ok"
                : worker?.healthy === false
                  ? "bad"
                  : "unknown"
            }
          >
            {worker?.healthy === true
              ? "alive"
              : worker?.healthy === false
                ? "stale"
                : "unknown"}
          </StatusBadge>
          <span className="ml-2">{seconds(s.worker_heartbeat_age_s)} ago</span>
        </Fact>
        <Fact label="Outbox">
          {s.outbox
            ? `${count(s.outbox.depth)} pending · oldest ${seconds(s.outbox.oldest_age_s)}`
            : "no data"}
        </Fact>
      </dl>
      {slo && (
        <div className="rounded-md border border-slate-300 p-3">
          <h3 className="label-caps mb-2">
            Own SLO — last {slo.window_minutes} min (target {pct(slo.objective)}{" "}
            success, p95 ≤ {slo.p95_target_ms} ms)
          </h3>
          <div className="flex flex-wrap items-center gap-4 text-sm text-slate-900">
            <StatusBadge
              tone={
                slo.met === true ? "ok" : slo.met === false ? "bad" : "unknown"
              }
            >
              {slo.met === true
                ? "met"
                : slo.met === false
                  ? "missed"
                  : "no traffic yet"}
            </StatusBadge>
            <span>availability {pct(slo.availability)}</span>
            <span>
              p95 {slo.p95_ms === null ? "no data" : `≤ ${slo.p95_ms} ms`}
            </span>
            <span>
              {count(slo.requests)} requests, {count(slo.errors)} errors
            </span>
          </div>
        </div>
      )}
      {s.ops_error && (
        <p className="text-sm text-amber-900">
          Ops data unavailable: {s.ops_error}
        </p>
      )}
    </section>
  );
}

export function AlertsTable({ alerts }: { alerts: AlertDetail[] }) {
  return (
    <table className="w-full text-sm" aria-label="Alert definitions">
      <thead className="label-caps text-left">
        <tr className="[&>th]:pr-4">
          <th className="py-2">Alert</th>
          <th>State</th>
          <th>Condition (window)</th>
          <th>Recovery</th>
          <th>Fired</th>
          <th>Cleared</th>
        </tr>
      </thead>
      <tbody>
        {alerts.map((a) => (
          <tr
            key={a.name}
            className={`row-hover border-t border-slate-200 align-top [&>td]:pr-4 ${a.state === "firing" ? "bg-red-50" : ""}`}
          >
            <td className="py-2 font-mono font-semibold">{a.name}</td>
            <td>
              <StatusBadge tone={alertTone(a.state)}>
                {a.state === "ok" ? "never fired" : a.state}
              </StatusBadge>
            </td>
            <td>
              {a.condition}{" "}
              <span className="text-slate-700">({a.window_seconds} s)</span>
            </td>
            <td>{a.recovery_condition}</td>
            <td className="whitespace-nowrap">
              {a.fired_at ? toBstDateTime(a.fired_at) : "—"}
            </td>
            <td className="whitespace-nowrap">
              {a.cleared_at ? toBstDateTime(a.cleared_at) : "—"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function EpisodeList({ episodes }: { episodes: AlertEpisode[] }) {
  if (episodes.length === 0)
    return <p className="text-sm text-slate-700">No alert has fired yet.</p>;
  return (
    <ul className="flex flex-col">
      {episodes.map((e) => (
        <li
          key={e.id}
          className="flex flex-col gap-1 border-t border-slate-200 py-3 first:border-t-0"
        >
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-mono font-semibold">{e.name}</span>
            <StatusBadge tone={alertTone(e.state)}>{e.state}</StatusBadge>
            <span className="text-slate-800">
              fired {toBstDateTime(e.fired_at)}
              {e.cleared_at
                ? ` · cleared ${toBstDateTime(e.cleared_at)}`
                : " · still firing"}
            </span>
          </div>
          <code className="block overflow-x-auto rounded bg-slate-100 px-2 py-1 font-mono text-xs text-slate-800">
            {JSON.stringify(e.evidence)}
          </code>
        </li>
      ))}
    </ul>
  );
}

export function SystemView() {
  const status = useSystemStatus();
  const alerts = useAlerts();
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-baseline justify-between">
        <h1 className="text-2xl font-semibold text-slate-900">System</h1>
        <p className="muted text-sm">
          Our own health · refreshes every 5 s · times in BST
        </p>
      </div>
      {status.data ? (
        <StatusCard s={status.data} />
      ) : status.isPending ? (
        <p className="text-sm text-slate-700">Loading status…</p>
      ) : (
        <p role="alert" className="card text-sm text-red-800">
          Can&apos;t reach the API: {describeError(status.error).message}
        </p>
      )}
      <section className="card flex flex-col gap-3" aria-label="Alerts">
        <h2 className="text-lg font-semibold text-slate-900">
          Alerts — condition, window, recovery
        </h2>
        <p className="text-sm text-slate-700">
          Each alert fires when its condition is true and clears only after the
          recovery period. The worker checks every 10 s; the API checks the
          worker heartbeat itself, so a dead worker still raises an alert.
        </p>
        {alerts.data?.unavailable ? (
          <p className="text-sm text-amber-900">{alerts.data.unavailable}</p>
        ) : alerts.data ? (
          <AlertsTable alerts={alerts.data.alerts} />
        ) : alerts.isPending ? (
          <p className="text-sm text-slate-700">Loading alerts…</p>
        ) : (
          <p role="alert" className="text-sm text-red-800">
            Could not load alerts: {describeError(alerts.error).message}
          </p>
        )}
      </section>
      <section className="card flex flex-col gap-3" aria-label="Alert history">
        <h2 className="text-lg font-semibold text-slate-900">
          Fire / clear history with evidence
        </h2>
        <EpisodeList episodes={alerts.data?.episodes ?? []} />
      </section>
    </div>
  );
}
