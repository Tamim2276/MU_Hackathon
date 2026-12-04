import type {
  HistoryEntry,
  Impact,
  ImpactAssessment,
  SeverityPatch,
} from "@/api/types";

/**
 * The latest impact_assessed event of an incident (Yeaser's Y6 writes it through IncidentCommand.record_impact).
 * Returns null when the incident has not been assessed yet. Later severity_changed events are a human
 * override; the header already shows the current severity, this is the measured assessment.
 */
export function latestImpact(history: HistoryEntry[]): ImpactAssessment | null {
  const events = history.filter((e) => e.event_type === "impact_assessed");
  const last = events.at(-1);
  const payload = last?.payload as
    { reason?: string; impact?: Impact } | undefined;
  if (!last || !payload?.impact) return null;
  const level = (last.after?.severity as string | undefined) ?? null;
  return {
    level,
    reason: payload.reason ?? last.note ?? "",
    impact: payload.impact,
    at: last.at,
    actor: last.actor,
  };
}

/** Human severity changes after the assessment (newest last). */
export function severityChanges(history: HistoryEntry[]): HistoryEntry[] {
  return history.filter((e) => e.event_type === "severity_changed");
}

type Built = { body: SeverityPatch } | { error: string };

export function buildSeverityPatch(
  level: string,
  reason: string,
  current: string | null,
): Built {
  if (!level) return { error: "Choose a severity." };
  if (level === current) return { error: `The severity is already ${level}.` };
  if (reason.trim().length < 5)
    return {
      error:
        "Give a reason (at least 5 characters) — it goes into the history.",
    };
  return { body: { severity: level, reason: reason.trim() } };
}
