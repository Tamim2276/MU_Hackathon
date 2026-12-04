import type { ServiceTile } from "@/api/types";
import { burn, count, pct, pctValue } from "@/lib/format";

function Stat({
  label,
  value,
  hint,
}: {
  label: string;
  value: string;
  hint?: string;
}) {
  return (
    <div>
      <div className="text-xs text-slate-500 uppercase">{label}</div>
      <div className="text-xl font-semibold">{value}</div>
      {hint && <div className="text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

/** 14B-1: rate, user-visible errors, burn with its windows, budget left, requests excluded per rule. */
export function ServiceTileCard({ tile }: { tile: ServiceTile }) {
  const fired = tile.burn.tier_fired;
  const rules = Object.entries(tile.excluded);
  return (
    <section
      aria-label={`Service ${tile.service}`}
      className={`rounded-lg border bg-white p-4 shadow-sm ${fired ? "border-red-400" : "border-slate-200"}`}
    >
      <header className="mb-3 flex items-baseline justify-between">
        <h2 className="text-lg font-semibold">{tile.service}</h2>
        <span className="text-xs text-slate-500">
          {tile.run_id ?? "no run"}
        </span>
      </header>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat
          label="Request rate"
          value={
            tile.request_rate_per_s === null
              ? "no data"
              : `${count(tile.request_rate_per_s)}/s`
          }
        />
        <Stat
          label="User-visible errors"
          value={pct(tile.user_visible_error_rate)}
        />
        <Stat
          label={`Burn ${tile.burn.short.window} / ${tile.burn.long.window}`}
          value={`${burn(tile.burn.short.value)} / ${burn(tile.burn.long.value)}`}
          hint={fired ? `tier ${fired} fired` : "no tier fired"}
        />
        <Stat
          label="Error budget left"
          value={pctValue(tile.budget_remaining_pct)}
        />
      </div>

      <table className="mt-4 w-full text-sm">
        <caption className="text-left text-xs text-slate-500 uppercase">
          Excluded from the SLI, per rule
        </caption>
        <tbody>
          {rules.length === 0 && (
            <tr>
              <td className="py-1 text-slate-500">
                no exclusion rules reported
              </td>
            </tr>
          )}
          {rules.map(([rule, removed]) => (
            <tr key={rule} className="border-t border-slate-100">
              <td className="py-1 font-mono">{rule}</td>
              <td className="py-1 text-right">{count(removed)} requests</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
