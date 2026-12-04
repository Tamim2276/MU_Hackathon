import type { IncidentFilters, IncidentStatus, Severity } from "@/api/types";
import type { Tone } from "@/components/StatusBadge";

export const NO_FILTERS: IncidentFilters = {
  status: "",
  severity: "",
  service: "",
  run_id: "",
};

/** "/incidents?status=…&severity=…" with only the filters that are set (the API ignores nothing else). */
export function incidentsPath(filters: IncidentFilters): string {
  const params = new URLSearchParams();
  (Object.keys(filters) as (keyof IncidentFilters)[]).forEach((key) => {
    const value = filters[key].trim();
    if (value) params.set(key, value);
  });
  const qs = params.toString();
  return qs ? `/incidents?${qs}` : "/incidents";
}

/** Severity colour: SEV-1 red, SEV-2 amber, SEV-3 info, UNATTRIBUTED / unknown grey. */
export function severityTone(severity: Severity | null | undefined): Tone {
  if (severity === "SEV-1") return "bad";
  if (severity === "SEV-2") return "warn";
  if (severity === "SEV-3") return "info";
  return "unknown";
}

/** Status colour: done = ok, escalated = bad, waiting for a human = warn, still working = info. */
export function statusTone(status: IncidentStatus): Tone {
  switch (status) {
    case "RESOLVED":
      return "ok";
    case "ESCALATED":
      return "bad";
    case "NEEDS_REVIEW":
    case "AWAITING_APPROVAL":
      return "warn";
    default:
      return "info";
  }
}

/** Distinct, sorted, non-empty values of one field (for filter dropdowns). */
export function distinct<T>(
  rows: T[],
  pick: (row: T) => string | null | undefined,
): string[] {
  return [...new Set(rows.map(pick).filter((v): v is string => !!v))].sort();
}
