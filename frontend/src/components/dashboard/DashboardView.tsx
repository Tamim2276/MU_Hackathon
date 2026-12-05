"use client";

import Link from "next/link";

import type { DashboardSummary, PlatformTiles } from "@/api/types";
import { count } from "@/lib/format";
import { toBst } from "@/lib/time";

import { StatusBadge, type Tone } from "@/components/StatusBadge";

import { GettingStarted } from "./GettingStarted";
import { ServiceTileCard } from "./ServiceTileCard";

const UNKNOWN = "unknown";

/** SEV-1 with open incidents is solid red; other open severities amber; zero stays neutral. */
function sevChip(sev: string, n: number): string {
  if (n > 0 && sev === "SEV-1") return "border-red-700 bg-red-700 text-white";
  if (n > 0) return "border-amber-600 bg-amber-100 text-slate-900";
  return "border-slate-300 bg-white text-slate-700";
}

function known<T>(value: T | null, show: (v: T) => string): string {
  return value === null ? UNKNOWN : show(value);
}

function PlatformPanel({ platform }: { platform: PlatformTiles }) {
  const { worker, outbox, actions, api } = platform;
  const rows: { k: string; tone: Tone; text: string }[] = [
    {
      k: "Worker",
      tone: worker.healthy === null ? "unknown" : worker.healthy ? "ok" : "bad",
      text:
        worker.healthy === null
          ? UNKNOWN
          : `${worker.healthy ? "healthy" : "STALLED"}${worker.heartbeat_age_s === null ? "" : ` · heartbeat ${worker.heartbeat_age_s}s ago`}`,
    },
    {
      k: "Action queue",
      tone:
        outbox.depth === null
          ? "unknown"
          : (outbox.oldest_age_s ?? 0) > 60
            ? "warn"
            : "ok",
      text:
        known(outbox.depth, (d) => `${d} queued`) +
        (outbox.oldest_age_s ? ` · oldest ${outbox.oldest_age_s}s` : ""),
    },
    {
      k: "Actions",
      tone:
        actions.succeeded === null
          ? "unknown"
          : (actions.failed ?? 0) > 0
            ? "warn"
            : "ok",
      text:
        actions.succeeded === null
          ? UNKNOWN
          : `${count(actions.succeeded)} ok · ${count(actions.failed)} failed`,
    },
    {
      k: "Platform API",
      tone: api.request_rate_per_s === null ? "unknown" : "info",
      text:
        api.request_rate_per_s === null
          ? UNKNOWN
          : `${api.request_rate_per_s}/s · p95 ${known(api.p95_ms, (v) => `${v} ms`)}`,
    },
  ];
  return (
    <section aria-label="Platform health" className="card">
      <h2 className="label-caps mb-3">Platform health</h2>
      <dl className="divide-y divide-slate-200 text-sm">
        {rows.map((r) => (
          <div
            key={r.k}
            className="row-hover -mx-2 flex items-center justify-between rounded px-2 py-2"
          >
            <dt className="text-slate-700">{r.k}</dt>
            <dd>
              <StatusBadge tone={r.tone}>{r.text}</StatusBadge>
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export function DashboardView({ data }: { data: DashboardSummary }) {
  const firing = data.alerts.filter((a) => a.state === "firing");
  return (
    <div className="space-y-4">
      <div className="flex items-baseline justify-between">
        <h1 className="text-2xl font-semibold">Dashboard</h1>
        <span className="text-xs text-slate-600">
          updated {toBst(data.generated_at)} · refreshes every 2 s
        </span>
      </div>

      <GettingStarted />

      <section aria-label="Incidents by severity" className="flex gap-3">
        {Object.entries(data.incidents).map(([sev, n]) => (
          <Link
            key={sev}
            href={`/incidents?severity=${sev}`}
            className={`rounded-md border px-4 py-2 text-sm font-medium shadow-sm transition-shadow duration-150 hover:shadow-md ${sevChip(sev, n)}`}
          >
            <span className="font-semibold">{n}</span> {sev}
          </Link>
        ))}
      </section>

      {data.services.length === 0 ? (
        <p className="rounded border border-dashed border-slate-300 bg-white p-6 text-slate-600">
          Nothing is being watched yet. Go to{" "}
          <Link className="text-emerald-700 underline" href="/try">
            Try it
          </Link>{" "}
          and run a sample: the service tiles fill in as its traffic replays.
        </p>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {data.services.map((tile) => (
            <ServiceTileCard
              key={`${tile.service}-${tile.run_id}`}
              tile={tile}
            />
          ))}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <PlatformPanel platform={data.platform} />
        <section aria-label="Alerts" className="card">
          <h2 className="label-caps mb-2">Alerts ({firing.length} firing)</h2>
          {data.alerts.length === 0 ? (
            <p className="text-sm text-slate-600">no alert data yet</p>
          ) : (
            <ul className="text-sm">
              {data.alerts.map((a) => (
                <li
                  key={a.name}
                  className="flex items-center justify-between gap-2 border-t border-slate-200 py-1"
                >
                  <span className="font-mono">{a.name}</span>
                  <span className="flex items-center gap-2">
                    <StatusBadge
                      tone={
                        a.state === "firing"
                          ? "bad"
                          : a.state === "resolved"
                            ? "ok"
                            : "unknown"
                      }
                    >
                      {a.state === "ok" ? "never fired" : a.state}
                    </StatusBadge>
                    {a.state === "firing" && a.fired_at && (
                      <span className="text-xs text-slate-700">
                        since {toBst(a.fired_at)}
                      </span>
                    )}
                    {a.state === "resolved" && a.cleared_at && (
                      <span className="text-xs text-slate-700">
                        cleared {toBst(a.cleared_at)}
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
