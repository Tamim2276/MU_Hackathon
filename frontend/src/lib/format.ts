/** Number formatting for SLIs, burn rates and counts. null/undefined never becomes "0" or "100%". */
const NO_DATA = "no data";

/** Ratio → percent: 0.142 → "14.2%", 0.9993 → "99.93%", 0.0007 → "0.07%". */
export function pct(ratio: number | null | undefined): string {
  if (ratio === null || ratio === undefined || Number.isNaN(ratio))
    return NO_DATA;
  return `${(ratio * 100).toLocaleString("en-US", { maximumFractionDigits: 2 })}%`;
}

/** A value that is already in percent (budget_remaining_pct: 98.36 → "98.36%"). */
export function pctValue(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value))
    return NO_DATA;
  return `${value.toLocaleString("en-US", { maximumFractionDigits: 2 })}%`;
}

/** Burn rate: 142 → "142×", 0.7 → "0.7×", 11.83 → "11.8×". */
export function burn(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value))
    return NO_DATA;
  return `${value.toLocaleString("en-US", { maximumFractionDigits: 1 })}×`;
}

/** Counts with separators: 25758 → "25,758". */
export function count(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value))
    return NO_DATA;
  return value.toLocaleString("en-US");
}
