import Link from "next/link";

import type { DashboardSummary, PlatformTiles } from "@/api/types";
import { count } from "@/lib/format";
import { toBst } from "@/lib/time";

import { ServiceTileCard } from "./ServiceTileCard";

const UNKNOWN = "unknown";

function known<T>(value: T | null, show: (v: T) => string): string {
  return value === null ? UNKNOWN : show(value);
}

function PlatformPanel({ platform }: { platform: PlatformTiles }) {
  const { worker, outbox, actions, api } = platform;
  const rows: [string, string][] = [
    [
      "Worker",
      worker.healthy === null
        ? UNKNOWN
        : `${worker.healthy ? "healthy" : "STALLED"}${worker.heartbeat_age_s === null ? "" : ` · heartbeat ${worker.heartbeat_age_s}s ago`}`,
    ],
    [
      "Action queue",
      known(outbox.depth, (d) => `${d} queued`) +
        (outbox.oldest_age_s ? ` · oldest ${outbox.oldest_age_s}s` : ""),
    ],
    [
      "Actions",
      actions.succeeded === null
        ? UNKNOWN
        : `${count(actions.succeeded)} ok · ${count(actions.failed)} failed`,
    ],
    [
      "Platform API",
      api.request_rate_per_s === null
        ? UNKNOWN
        : `${api.request_rate_per_s}/s · p95 ${known(api.p95_ms, (v) => `${v} ms`)}`,
    ],
  ];
  return (
    <section
      aria-label="Platform health"
      className="rounded-lg border border-slate-200 bg-white p-4"
    >
      <h2 className="mb-2 text-sm font-semibold text-slate-600 uppercase">
        Platform health
      </h2>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-slate-500">{k}</dt>
            <dd>{v}</dd>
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
        <span className="text-xs text-slate-500">
          updated {toBst(data.generated_at)} · refreshes every 2 s
        </span>
      </div>

      <section aria-label="Incidents by severity" className="flex gap-3">
        {Object.entries(data.incidents).map(([sev, n]) => (
          <Link
            key={sev}
            href={`/incidents?severity=${sev}`}
            className={`rounded border px-3 py-2 text-sm ${n > 0 && sev === "SEV-1" ? "border-red-400 bg-red-50" : "border-slate-200 bg-white"}`}
          >
            <span className="font-semibold">{n}</span> {sev}
          </Link>
        ))}
      </section>

      {data.services.length === 0 ? (
        <p className="rounded border border-dashed border-slate-300 bg-white p-6 text-slate-600">
          No service data yet. Replay a scenario on the{" "}
          <Link className="text-emerald-700 underline" href="/scenarios">
            Scenarios
          </Link>{" "}
          page — loading a fixture is not detecting; the tiles fill as the
          scenario clock runs.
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
        <section
          aria-label="Alerts"
          className="rounded-lg border border-slate-200 bg-white p-4"
        >
          <h2 className="mb-2 text-sm font-semibold text-slate-600 uppercase">
            Alerts ({firing.length} firing)
          </h2>
          {data.alerts.length === 0 ? (
            <p className="text-sm text-slate-500">no alert data yet</p>
          ) : (
            <ul className="text-sm">
              {data.alerts.map((a) => (
                <li
                  key={a.name}
                  className="flex justify-between border-t border-slate-100 py-1"
                >
                  <span className="font-mono">{a.name}</span>
                  <span
                    className={
                      a.state === "firing"
                        ? "font-semibold text-red-700"
                        : "text-slate-500"
                    }
                  >
                    {a.state}{" "}
                    {a.state === "firing"
                      ? toBst(a.fired_at)
                      : toBst(a.cleared_at)}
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
