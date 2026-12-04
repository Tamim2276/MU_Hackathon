import type { IndicatorSnapshot } from "@/api/types";
import { burn, pct } from "@/lib/format";

function firedTiers(s: IndicatorSnapshot): string {
  const fired = s.tiers.filter((t) => t.fired).map((t) => t.tier);
  return fired.length === 0 ? "none" : fired.map((t) => `tier ${t}`).join(", ");
}

/** Same stored data, two configurations: shows that nothing is hard-coded (R1). */
export function BeforeAfter({
  before,
  after,
}: {
  before: IndicatorSnapshot;
  after: IndicatorSnapshot;
}) {
  const rows: [string, string, string][] = [
    [
      "Config version",
      String(before.config_version),
      String(after.config_version),
    ],
    ["Objective", pct(before.objective), pct(after.objective)],
    [
      "Requests used (same stored rows)",
      String(before.totals.seen),
      String(after.totals.seen),
    ],
    ["User-visible SLI", pct(before.sli), pct(after.sli)],
    [
      `Burn (${before.single_window_burn.window})`,
      burn(before.single_window_burn.burn),
      burn(after.single_window_burn.burn),
    ],
    ["Tiers fired", firedTiers(before), firedTiers(after)],
  ];
  return (
    <table aria-label="Before and after" className="w-full text-sm">
      <thead className="text-left text-xs text-slate-500 uppercase">
        <tr>
          <th className="py-1">Run {after.run_id}</th>
          <th>Before</th>
          <th>After</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, b, a]) => (
          <tr key={label} className="border-t border-slate-100">
            <td className="py-1">{label}</td>
            <td>{b}</td>
            <td className={a !== b ? "font-semibold text-emerald-700" : ""}>
              {a}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
