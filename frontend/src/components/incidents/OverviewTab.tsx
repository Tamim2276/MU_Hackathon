"use client";

import { useIndicator } from "@/api/hooks";
import type {
  ExclusionResult,
  IndicatorSnapshot,
  TierResult,
} from "@/api/types";
import { StatusBadge } from "@/components/StatusBadge";
import { describeError } from "@/components/Toast";
import { burn, count, pct, pctValue } from "@/lib/format";
import { toBstDateTime } from "@/lib/time";

function Stat({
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

/** "both paths agree" line: the request-row SLI checked against the metric-series SLI (R1, 14C-1). */
export function pathsText(s: IndicatorSnapshot): string {
  const other = s.other_path;
  if (!other) return "second path not reported";
  if (other.agrees === null || other.agrees === undefined)
    return `${other.path} path: ${other.note ?? "no result yet"}`;
  return `${other.path} path SLI ${pct(other.sli)} — ${other.agrees ? "agrees" : "DISAGREES"}`;
}

export function IndicatorCard({ s }: { s: IndicatorSnapshot }) {
  return (
    <section className="card flex flex-col gap-4" aria-label="Indicator">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold text-slate-900">
          User-visible SLI — {s.service}
        </h2>
        <span className="text-sm text-slate-700">
          as of {toBstDateTime(s.as_of)} · path {s.path ?? "requests"} · config
          v{s.config_version}
        </span>
      </div>
      {s.no_data ? (
        <StatusBadge tone="unknown">
          no data in the window — never shown as 100%
        </StatusBadge>
      ) : (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <Stat
            label="SLI"
            value={pct(s.sli)}
            sub={`objective ${pct(s.objective)}`}
          />
          <Stat
            label="User-visible error rate"
            value={pct(s.error_rate)}
            sub={`${count(s.totals.user_visible_errors)} of ${count(s.totals.user_visible)} requests`}
          />
          <Stat
            label="Error budget used"
            value={pctValue(s.budget?.consumed_pct)}
            sub={
              s.budget
                ? `${pctValue(s.budget.remaining_pct)} left of ${count(s.budget.allowed_failures)} allowed failures`
                : undefined
            }
          />
          <Stat
            label={`Single-window burn (${s.single_window_burn.window ?? "?"})`}
            value={burn(s.single_window_burn.burn)}
          />
        </div>
      )}
      <p className="text-sm text-slate-800">
        <span className="font-semibold">Second path: </span>
        {pathsText(s)}
      </p>
      {s.decision && (
        <p className="text-sm text-slate-800">
          <span className="font-semibold">Decision: </span>
          {s.decision.page ? "page" : "no page"} — {s.decision.reason}
        </p>
      )}
      {s.gaps && s.gaps.length > 0 && (
        <p className="text-sm text-amber-900">
          <span className="font-semibold">Gaps: </span>
          {s.gaps.join(" · ")}
        </p>
      )}
    </section>
  );
}

export function ExclusionsTable({
  rows,
  seen,
}: {
  rows: ExclusionResult[];
  seen: number;
}) {
  return (
    <section className="card" aria-label="Exclusions">
      <h2 className="mb-2 text-lg font-semibold text-slate-900">
        What each exclusion rule removed
      </h2>
      <p className="mb-3 text-sm text-slate-700">
        {count(seen)} requests seen. “SLI without” is the SLI if only that rule
        were turned off.
      </p>
      {rows.length === 0 ? (
        <p className="text-sm text-slate-700">No exclusion rules configured.</p>
      ) : (
        <table className="w-full text-sm">
          <thead className="label-caps text-left">
            <tr>
              <th className="py-2">Rule</th>
              <th>Enabled</th>
              <th className="text-right">Removed</th>
              <th className="text-right">SLI without this rule</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr
                key={r.rule_id}
                className="row-hover border-t border-slate-200"
              >
                <td className="py-2 font-mono">{r.rule_id}</td>
                <td>{r.enabled ? "yes" : "no (disabled)"}</td>
                <td className="text-right">{count(r.removed)}</td>
                <td className="text-right">{pct(r.sli_without)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function BurnTable({
  tiers,
  assumption,
}: {
  tiers: TierResult[];
  assumption: IndicatorSnapshot["assumption"];
}) {
  const alt = assumption?.alternative;
  return (
    <section className="card" aria-label="Burn rate ladder">
      <h2 className="mb-2 text-lg font-semibold text-slate-900">
        Burn-rate ladder (a tier fires only when both windows burn)
      </h2>
      <table className="w-full text-sm">
        <thead className="label-caps text-left">
          <tr>
            <th className="py-2">Tier</th>
            <th>Windows (long / short)</th>
            <th className="text-right">Long burn</th>
            <th className="text-right">Short burn</th>
            <th className="text-right">Factor</th>
            <th className="pl-6">Result</th>
            {alt && <th className="text-right">Long burn ({alt.mode})</th>}
          </tr>
        </thead>
        <tbody>
          {tiers.map((t) => (
            <tr
              key={t.tier}
              className={`row-hover border-t border-slate-200 ${t.fired ? "bg-red-50" : ""}`}
            >
              <td className="py-2 font-semibold">{t.tier}</td>
              <td>
                {t.long} / {t.short}
              </td>
              <td className="text-right">{burn(t.long_burn)}</td>
              <td className="text-right">{burn(t.short_burn)}</td>
              <td className="text-right">≥ {burn(t.factor)}</td>
              <td className="pl-6">
                <StatusBadge tone={t.fired ? "bad" : "ok"}>
                  {t.fired ? `fired → ${t.action}` : "not fired"}
                </StatusBadge>
                {t.note && (
                  <span className="ml-2 text-xs text-slate-700">{t.note}</span>
                )}
              </td>
              {alt && (
                <td className="text-right">{burn(alt.long_burns[t.long])}</td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {assumption && (
        <p className="mt-3 rounded-md border border-sky-700 bg-sky-50 p-3 text-sm text-sky-950">
          <span className="font-semibold">
            Assumption: {assumption.mode} ({assumption.data_minutes} min of
            data).{" "}
          </span>
          {assumption.note}
          {alt &&
            ` The last column shows the ${alt.mode} reading for comparison.`}
        </p>
      )}
    </section>
  );
}

export function OverviewTab({
  runId,
  service,
}: {
  runId: string;
  service: string;
}) {
  const q = useIndicator(runId, service);
  if (q.isPending)
    return <p className="text-sm text-slate-700">Loading indicator…</p>;
  if (!q.data)
    return (
      <p role="alert" className="text-sm text-red-800">
        Could not load the indicator: {describeError(q.error).message}
      </p>
    );
  const s = q.data;
  return (
    <div className="flex flex-col gap-4">
      <IndicatorCard s={s} />
      <ExclusionsTable rows={s.exclusions ?? []} seen={s.totals.seen} />
      <BurnTable tiers={s.tiers} assumption={s.assumption} />
    </div>
  );
}
