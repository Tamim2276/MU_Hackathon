import { formatInTimeZone } from "date-fns-tz";

/**
 * Times are stored and sent in UTC; the UI shows Bangladesh time (UTC+6, "BST" in this project).
 * Matches config/slo.yaml → timezone.display. Bangladesh has no daylight saving, so a fixed offset is exact.
 */
export const DISPLAY_OFFSET = "+06:00";

function parse(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** "2026-12-02T20:01:00Z" → "02:01:00 BST". Missing or invalid input → "—". */
export function toBst(iso: string | null | undefined): string {
  const d = parse(iso);
  return d ? `${formatInTimeZone(d, DISPLAY_OFFSET, "HH:mm:ss")} BST` : "—";
}

/** "2026-12-02T20:01:00Z" → "2026-12-03 02:01:00 BST" (the date can change: UTC 20:00 is 02:00 next day). */
export function toBstDateTime(iso: string | null | undefined): string {
  const d = parse(iso);
  return d
    ? `${formatInTimeZone(d, DISPLAY_OFFSET, "yyyy-MM-dd HH:mm:ss")} BST`
    : "—";
}

/** Age like "10 min ago" relative to `now` (pass the scenario clock during replays). */
export function ageFrom(iso: string | null | undefined, now: Date): string {
  const d = parse(iso);
  if (!d) return "—";
  const s = Math.max(0, Math.round((now.getTime() - d.getTime()) / 1000));
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
