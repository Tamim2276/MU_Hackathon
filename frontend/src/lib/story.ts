/**
 * The incident as a story (final plan, track 3, step 2): six steps and "What should I do now?",
 * both computed from the incident status only (no IDs, no expected values).
 */
import type { IncidentDetail, IncidentStatus, Severity } from "@/api/types";
import type { Permission } from "@/lib/permissions";

export const STEPS = [
  "What happened",
  "Why",
  "Who is affected",
  "Fix plan",
  "Approve",
  "Is it fixed?",
] as const;

/** The detail tabs a step or a "do now" button opens (the expert view keeps them all). */
export type DetailTab =
  | "Overview"
  | "Cause"
  | "Impact"
  | "Plan & actions"
  | "Verify & close"
  | "History"
  | "Agent";

export const STEP_TAB: Record<(typeof STEPS)[number], DetailTab> = {
  "What happened": "Overview",
  Why: "Cause",
  "Who is affected": "Impact",
  "Fix plan": "Plan & actions",
  Approve: "Plan & actions",
  "Is it fixed?": "Verify & close",
};

/** 0-based index of the step in progress; every step before it is done. 6 = all done (closed). */
export function currentStep(status: IncidentStatus, closed: boolean): number {
  if (closed || status === "RESOLVED") return STEPS.length; // RESOLVED = closed by a person
  switch (status) {
    case "DETECTED":
      return 0;
    case "ATTRIBUTING":
    case "NEEDS_REVIEW":
      return 1;
    case "ATTRIBUTED":
      return 2;
    case "PLANNING":
      return 3;
    case "AWAITING_APPROVAL":
    case "ESCALATED":
      return 4;
    case "EXECUTING":
    case "VERIFYING":
      return 5;
    default:
      return 0;
  }
}

/** The step needs a person (amber) rather than the machine (blue). */
export function stepBlocked(status: IncidentStatus): boolean {
  return status === "NEEDS_REVIEW" || status === "ESCALATED";
}

export type DoNow = {
  title: string;
  text: string;
  /** Main button; absent while the platform is working and the person only waits. */
  action?: {
    label: string;
    tab: DetailTab;
    permission?: Permission;
    verb?: string;
    /** "propose": the button itself asks the planner for a plan (POST /incidents/{id}/plans {}). */
    run?: "propose";
  };
  waiting: boolean;
};

export function doNow(
  inc: Pick<IncidentDetail, "status" | "closed_at" | "service">,
  /** Executions so far; an approved action does nothing until someone presses Execute. */
  executions?: { status: string }[],
  /** recovery_verified recorded for the current attempt: a person may close. */
  verified = false,
): DoNow {
  if (inc.closed_at || inc.status === "RESOLVED")
    return {
      title: "Nothing to do: this incident is closed",
      text: "Users recovered and the incident was closed. The full record stays in the history.",
      action: { label: "See what happened", tab: "History" },
      waiting: false,
    };
  switch (inc.status) {
    case "DETECTED":
    case "ATTRIBUTING":
      return {
        title: "Wait: the AI is finding the cause",
        text: `Users of ${inc.service} are failing. The AI is checking recent changes, logs and traces. This takes a few seconds.`,
        waiting: true,
      };
    case "NEEDS_REVIEW":
      return {
        title: "Answer the question",
        text: "The AI could not prove a cause, so it did not guess and asks you. Look at the evidence and confirm, correct or decline it.",
        action: {
          label: "Answer the question",
          tab: "Cause",
          permission: "confirm_attribution",
          verb: "confirm the cause",
        },
        waiting: false,
      };
    case "ATTRIBUTED":
      return {
        title: "Prepare the fix",
        text: "The cause is found. Ask for the safest fix: the platform writes a plan from the cause. Nothing changes until you approve it.",
        action: {
          label: "Prepare the fix plan",
          tab: "Plan & actions",
          permission: "approve_action",
          verb: "prepare the fix",
          run: "propose",
        },
        waiting: false,
      };
    case "PLANNING":
      return {
        title: "Wait: the fix plan is being checked",
        text: "Each step of the plan goes through the safety checks before it is shown to you.",
        action: { label: "Watch the plan", tab: "Plan & actions" },
        waiting: true,
      };
    case "AWAITING_APPROVAL":
      return {
        title: "Approve the fix",
        text: "A fix is ready. Nothing changes until a person approves the exact action. Read it, then approve and run it.",
        action: {
          label: "Approve the fix",
          tab: "Plan & actions",
          permission: "approve_action",
          verb: "approve the fix",
        },
        waiting: false,
      };
    case "EXECUTING":
      if (executions !== undefined && executions.length === 0)
        return {
          title: "Run the approved fix",
          text: "You approved the fix. Press Execute to apply it: it runs once, even if the button is pressed twice.",
          action: {
            label: "Run the fix",
            tab: "Plan & actions",
            permission: "execute_action",
            verb: "run the fix",
          },
          waiting: false,
        };
      return {
        title: "Wait: the fix is being applied",
        text: "The approved action is running. It is applied once, even if someone presses the button twice.",
        action: { label: "Watch the fix", tab: "Plan & actions" },
        waiting: true,
      };
    case "VERIFYING":
      if (verified)
        return {
          title: "Close the incident",
          text: "Users recovered and stayed recovered. Close the incident to finish; you can reopen it if the problem comes back.",
          action: {
            label: "Close the incident",
            tab: "Verify & close",
            permission: "close_incident",
            verb: "close the incident",
          },
          waiting: false,
        };
      return {
        title: "Wait: checking that users recovered",
        text: "The fix is applied. The platform now checks that users really recovered and stay recovered before the incident can close.",
        action: { label: "See the check", tab: "Verify & close" },
        waiting: true,
      };
    case "ESCALATED":
      return {
        title: "A person must take over",
        text: "The platform stopped acting on its own (for example the fix did not help or a safety rule said no). Read why and decide the next step.",
        action: { label: "See why it stopped", tab: "Plan & actions" },
        waiting: false,
      };
    default:
      return {
        title: "Look at the details",
        text: "",
        action: { label: "Open details", tab: "Overview" },
        waiting: false,
      };
  }
}

export const SEVERITY_TEXT: Record<Severity, string> = {
  "SEV-1": "Many users are failing right now",
  "SEV-2": "Some users are failing",
  "SEV-3": "A few users are affected; the promise to users is at risk",
  UNATTRIBUTED: "Users are failing, but the cause is not proven yet",
};

/** "12% of requests to payments-api are failing" from the indicator; null when there is no data. */
export function failingText(
  errorRate: number | null | undefined,
  service: string,
): string | null {
  if (errorRate === null || errorRate === undefined || Number.isNaN(errorRate))
    return null;
  const p = errorRate * 100;
  const shown =
    p >= 10 ? Math.round(p).toString() : p >= 1 ? p.toFixed(1) : p.toFixed(2);
  return `${shown}% of requests to ${service} are failing`;
}

type CauseLike = {
  decision: "ATTRIBUTED" | "NEEDS_REVIEW" | "UNATTRIBUTED";
  object_kind: string | null;
  object_name: string | null;
  changes: { field: string; previous: string | null; current: string | null }[];
  cause_kind: string;
  reason: string;
};

/** ② Why, in one sentence. */
export function causeText(a: CauseLike | undefined): string {
  if (!a || !a.decision) return "The AI has not proposed a cause yet.";
  if (a.decision === "NEEDS_REVIEW")
    return "The AI could not prove a cause, so it did not guess. A person checks the evidence.";
  if (a.decision === "UNATTRIBUTED")
    return "No cause was found in the changes, pods or dependencies searched.";
  const what = [a.object_kind, a.object_name].filter(Boolean).join(" ");
  const c = Array.isArray(a.changes) ? a.changes[0] : undefined;
  if (c)
    return `A change to ${what || "the configuration"}: ${c.field} went from ${c.previous ?? "nothing"} to ${c.current ?? "nothing"}.`;
  if (a.cause_kind === "pod")
    return `A failing pod${what ? ` (${what})` : ""}.`;
  if (a.cause_kind === "dependency")
    return `A dependency${what ? ` (${what})` : ""} is failing.`;
  return a.reason || "Cause found; see the details.";
}

/** ④ Fix plan, in one sentence: the first action in plain words. */
export function planText(
  plans:
    | {
        status: string;
        actions: {
          type: string;
          target: string;
          params: Record<string, unknown>;
        }[];
      }[]
    | undefined,
): string {
  const plan = Array.isArray(plans) ? plans[0] : undefined;
  const a = Array.isArray(plan?.actions) ? plan.actions[0] : undefined;
  if (!plan || !a) return "No fix plan yet.";
  const verb = String(a.type ?? "change").replaceAll("_", " ");
  const params = a.params ?? {};
  const field = typeof params.field === "string" ? params.field : null;
  const value = params.value ?? params.to ?? params.current;
  const more =
    plan.actions.length > 1
      ? ` (+${plan.actions.length - 1} more step${plan.actions.length > 2 ? "s" : ""})`
      : "";
  return `${verb[0].toUpperCase()}${verb.slice(1)} on ${a.target}${field ? `: set ${field}${value !== undefined ? ` to ${String(value)}` : ""}` : ""}${more}.`;
}

/** The error rate the detector saw when it opened the incident, read from its summary ("… errors 14.2% …"). */
export function detectedRate(
  summary: string | null | undefined,
): number | null {
  const m = /errors?\s+([\d.]+)%/i.exec(summary ?? "");
  if (!m) return null;
  const v = Number(m[1]);
  return Number.isFinite(v) ? v / 100 : null;
}
