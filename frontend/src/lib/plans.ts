import type {
  Attribution,
  PlanCreateBody,
  PlannedAction,
  Verdict,
} from "@/api/types";
import type { Tone } from "@/components/StatusBadge";

/** Mechanisms the planner knows (Ragib, domain/safety/builder.py → Mechanism). */
export const MECHANISMS = [
  "pool_limit_lowered",
  "canary_failing",
  "limiter_tightened",
  "retries_amplified",
  "pod_crash_loop",
  "outlier_settings",
  "metastable_storm",
  "dependency_saturation",
  "flag_configmap",
  "gray_failure",
  "insufficient_evidence",
] as const;
export type Mechanism = (typeof MECHANISMS)[number];

/**
 * A starting suggestion for the mechanism, read from the attribution's changed fields and cause kind
 * (the mechanism catalogue of BUILD_PLAN 4.9). The operator sees it in a dropdown and can change it;
 * nothing here depends on a scenario, id or name.
 */
export function suggestMechanism(a: Attribution | undefined): Mechanism {
  if (!a || a.decision === "UNATTRIBUTED" || a.cause_kind === "none")
    return "insufficient_evidence";
  if (a.cause_kind === "pod") return "pod_crash_loop";
  if (a.cause_kind === "dependency") return "dependency_saturation";
  const fields = a.changes.map((c) => c.field.toLowerCase()).join(" ");
  if (fields.includes("connectionpool")) return "pool_limit_lowered";
  if (fields.includes("outlierdetection")) return "outlier_settings";
  if (fields.includes("retries")) return "retries_amplified";
  if (fields.includes("token") || fields.includes("ratelimit"))
    return "limiter_tightened";
  if (fields.includes("subset") || fields.includes("canary"))
    return "canary_failing";
  return "insufficient_evidence";
}

/** POST /incidents/{id}/plans body from the attribution and the chosen mechanism. */
export function planCreateFrom(
  a: Attribution,
  mechanism: Mechanism,
  adapter: PlanCreateBody["remediation_adapter"],
): PlanCreateBody {
  const target =
    a.object_kind && a.object_name
      ? `${a.object_kind}/${a.object_name}`
      : (a.service ?? "");
  return {
    mechanism,
    target,
    target_service: a.object_name,
    changes: a.changes.map((c) => ({
      field: c.field,
      previous: c.previous ?? "",
      current: c.current ?? "",
    })),
    remediation_adapter: adapter,
    missing: a.missing,
  };
}

export function verdictTone(
  v: Verdict["outcome"] | PlannedAction["decision"],
): Tone {
  if (v === "pass" || v === "allow") return "ok";
  if (v === "hold") return "warn";
  return "bad";
}

/** Words for a decision, so colour is never the only signal. */
export function decisionWord(d: PlannedAction["decision"]): string {
  if (d === "allow") return "allowed — may run";
  if (d === "hold") return "held — needs a named human";
  return "refused";
}

export function reversibleText(r: PlannedAction["reversible"]): string {
  if (r === true) return "reversible";
  if (r === false) return "not reversible";
  return String(r);
}

/** A fresh idempotency key; the same key is reused by "Send again". */
export function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto)
    return `ui-${crypto.randomUUID()}`;
  return `ui-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}
