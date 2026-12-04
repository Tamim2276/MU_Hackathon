import type { ServiceTile } from "@/api/types";
import { burn, count, pct, pctValue } from "@/lib/format";

function Stat({
  label,
  value,
  hint,
  alarm,
}: {
  label: string;
  value: string;
  hint?: string;
  alarm?: boolean;
}) {
  return (
    <div>
      <div className="label-caps">{label}</div>
      <div
        className={`text-2xl font-semibold ${alarm ? "text-red-700" : "text-slate-900"}`}
      >
        {value}
      </div>
      {hint && (
        <span
          className={`mt-1 inline-block rounded px-1.5 text-xs font-semibold ${alarm ? "bg-red-700 text-white" : "bg-slate-100 text-slate-700"}`}
        >
          {hint}
        </span>
      )}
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
      className={`card ${fired ? "border-red-600 ring-2 ring-red-600" : ""}`}
    >
      <header className="mb-3 flex items-baseline justify-between">
        <h2 className="text-lg font-semibold">{tile.service}</h2>
        <span className="font-mono text-xs text-slate-600">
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
          alarm={Boolean(fired)}
        />
        <Stat
          label={`Burn ${tile.burn.short.window} / ${tile.burn.long.window}`}
          value={`${burn(tile.burn.short.value)} / ${burn(tile.burn.long.value)}`}
          hint={fired ? `tier ${fired} fired` : "no tier fired"}
          alarm={Boolean(fired)}
        />
        <Stat
          label="Error budget left"
          value={pctValue(tile.budget_remaining_pct)}
        />
      </div>

      <table className="mt-4 w-full text-sm">
        <caption className="label-caps pb-1 text-left">
          Excluded from the SLI, per rule
        </caption>
        <tbody>
          {rules.length === 0 && (
            <tr>
              <td className="py-1 text-slate-600">
                no exclusion rules reported
              </td>
            </tr>
          )}
          {rules.map(([rule, removed]) => (
            <tr key={rule} className="row-hover border-t border-slate-200">
              <td className="py-1.5 font-mono text-slate-800">{rule}</td>
              <td className="py-1.5 text-right font-medium">
                {count(removed)} requests
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
