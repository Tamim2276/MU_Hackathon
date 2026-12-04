import type { Execution, HistoryEntry } from "@/api/types";

/** Events after which an earlier recovery verification no longer counts (Ragib, lifecycle _NEW_ATTEMPT). */
const NEW_ATTEMPT = new Set([
  "approval_granted",
  "action_dispatched",
  "verification_failed",
  "incident_reopened",
]);

export type VerifyState = {
  /** The fix reached the live system: an execution was applied. */
  applied: Execution | undefined;
  /** recovery_verified recorded for the current attempt → a human may close. */
  verified: HistoryEntry | undefined;
  /** The last failed verification, if any (reason says cause removed vs symptom persists). */
  failed: HistoryEntry | undefined;
  /** incident_resolved event once closed. */
  closure: HistoryEntry | undefined;
  /** closure_refused events (a close was tried without a verification). */
  refusals: HistoryEntry[];
};

export function verifyState(
  history: HistoryEntry[],
  executions: Execution[],
): VerifyState {
  const sorted = [...history].sort((a, b) => a.seq - b.seq);
  let verified: HistoryEntry | undefined;
  let failed: HistoryEntry | undefined;
  for (const e of sorted) {
    if (e.event_type === "recovery_verified") verified = e;
    else if (NEW_ATTEMPT.has(e.event_type)) verified = undefined;
    if (e.event_type === "verification_failed") failed = e;
  }
  return {
    applied: [...executions].reverse().find((x) => x.status === "applied"),
    verified,
    failed,
    closure: [...sorted]
      .reverse()
      .find((e) => e.event_type === "incident_resolved"),
    refusals: sorted.filter((e) => e.event_type === "closure_refused"),
  };
}

/** Why Close is disabled, in plain words; null when it may be pressed. */
export function closeBlockedReason(
  status: string,
  s: VerifyState,
): string | null {
  if (status === "RESOLVED") return "Already closed.";
  if (status !== "VERIFYING")
    return `Close is possible only while VERIFYING after a fix — the incident is ${status}.`;
  if (!s.verified)
    return "Not verified yet: users must stay recovered for the whole hold period first.";
  return null;
}

/** Distinct event types for the History filter, in first-seen order. */
export function eventTypes(history: HistoryEntry[]): string[] {
  return [...new Set(history.map((e) => e.event_type))];
}

/** Short text for before/after objects in the timeline. */
export function changeText(before: unknown, after: unknown): string {
  const show = (v: unknown) =>
    v === null || v === undefined
      ? ""
      : typeof v === "object"
        ? Object.entries(v as Record<string, unknown>)
            .map(
              ([k, x]) =>
                `${k}: ${typeof x === "object" ? JSON.stringify(x) : String(x)}`,
            )
            .join(", ")
        : String(v);
  const b = show(before);
  const a = show(after);
  if (!b && !a) return "";
  return b ? `${b} → ${a || "—"}` : a;
}
