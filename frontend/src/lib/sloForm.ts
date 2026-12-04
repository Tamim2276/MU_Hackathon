import type { Assumption, SloConfigView, SloPatch } from "@/api/types";

export type SloForm = {
  objectivePct: string; // what the user types: "99.9"
  windowDays: string;
  assumption: Assumption;
  exclusions: Record<string, boolean>;
  reason: string;
};

export function formFrom(config: SloConfigView, service: string): SloForm {
  const svc =
    config.services.find((s) => s.service === service) ?? config.services[0];
  return {
    objectivePct: String(Math.round(svc.objective * 100000) / 1000),
    windowDays: String(svc.window_days),
    assumption: config.long_window_assumption,
    exclusions: Object.fromEntries(
      config.exclusions.map((e) => [e.id, e.enabled]),
    ),
    reason: "",
  };
}

/**
 * Validate and build the PATCH body with only what changed. Objective must be strictly between
 * 0 and 1 (a 100% objective has no error budget, ET-05). A reason is always required (R1: versioned).
 */
export function buildPatch(
  form: SloForm,
  config: SloConfigView,
  service: string,
): { patch: SloPatch | null; errors: string[] } {
  const errors: string[] = [];
  const svc =
    config.services.find((s) => s.service === service) ?? config.services[0];
  const pctText = form.objectivePct.trim();
  const pct = Number(pctText);
  if (pctText === "" || !Number.isFinite(pct) || pct <= 0 || pct >= 100) {
    errors.push("Objective must be a number above 0 and below 100 (%).");
  }
  const days = Number(form.windowDays);
  if (!Number.isInteger(days) || days < 1)
    errors.push("Window must be a whole number of days (1 or more).");
  if (form.reason.trim().length < 5)
    errors.push(
      "Give a reason (at least 5 characters) — every change is versioned.",
    );
  if (errors.length > 0) return { patch: null, errors };

  const patch: SloPatch = { reason: form.reason.trim() };
  const objective = Math.round((pct / 100) * 1e9) / 1e9;
  if (objective !== svc.objective) patch.objective = objective;
  if (days !== svc.window_days) patch.window_days = days;
  if (form.assumption !== config.long_window_assumption)
    patch.long_window_assumption = form.assumption;
  const changedRules = Object.fromEntries(
    config.exclusions
      .filter((e) => form.exclusions[e.id] !== e.enabled)
      .map((e) => [e.id, form.exclusions[e.id]]),
  );
  if (Object.keys(changedRules).length > 0) patch.exclusions = changedRules;
  if (Object.keys(patch).length === 1)
    return { patch: null, errors: ["Nothing changed."] };
  return { patch, errors: [] };
}
