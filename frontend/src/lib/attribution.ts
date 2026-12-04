import type {
  Attribution,
  AttributionDecisionBody,
  EvidenceItem,
} from "@/api/types";
import type { Tone } from "@/components/StatusBadge";

export type CorrectionForm = {
  objectName: string;
  changes: { field: string; previous: string; current: string }[];
  rationale: string;
};

type Built = { body: AttributionDecisionBody } | { error: string };

/** Correction form prefilled from the proposed attribution (null values become empty strings). */
export function correctionFrom(a: Attribution): CorrectionForm {
  return {
    objectName: a.object_name ?? "",
    changes: (a.changes.length
      ? a.changes
      : [{ field: "", previous: "", current: "" }]
    ).map((c) => ({
      field: c.field ?? "",
      previous: c.previous ?? "",
      current: c.current ?? "",
    })),
    rationale: "",
  };
}

/** POST body for "correct": the operator's object + field changes, with a rationale (stored as COR-…). */
export function buildCorrection(form: CorrectionForm, a: Attribution): Built {
  if (!a.id)
    return {
      error: "This attribution has no id yet; wait for it to be stored.",
    };
  const objectName = form.objectName.trim();
  if (!objectName) return { error: "Name the object that really changed." };
  const changes = form.changes
    .map((c) => ({
      field: c.field.trim(),
      previous: c.previous.trim(),
      current: c.current.trim(),
    }))
    .filter((c) => c.field || c.previous || c.current);
  if (changes.length === 0) return { error: "Add at least one changed field." };
  if (changes.some((c) => !c.field))
    return { error: "Every change needs a field name." };
  if (form.rationale.trim().length < 5)
    return {
      error:
        "Explain the correction (at least 5 characters) — it is reused later.",
    };
  return {
    body: {
      decision: "correct",
      rationale: form.rationale.trim(),
      corrected: {
        id: a.id,
        object_name: objectName,
        changes,
        ruled_out: a.ruled_out,
      },
    },
  };
}

/** "spans, logs\nchange history" → ["spans", "logs", "change history"]. */
export function parseMissing(text: string): string[] {
  return text
    .split(/[,\n]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function buildDecline(reason: string, missingText: string): Built {
  if (reason.trim().length < 5)
    return { error: "Say why the cause is declined (at least 5 characters)." };
  return {
    body: {
      decision: "decline",
      reason: reason.trim(),
      missing: parseMissing(missingText),
    },
  };
}

export function buildConfirm(note: string): Built {
  return { body: { decision: "confirm", note: note.trim() } };
}

/** Decision colour: attributed = ok, needs review = warn, unattributed = unknown (never red: it is honest). */
export function decisionTone(d: Attribution["decision"]): Tone {
  if (d === "ATTRIBUTED") return "ok";
  if (d === "NEEDS_REVIEW") return "warn";
  return "unknown";
}

export function supportTone(s: Attribution["support"]): Tone {
  if (s === "supported") return "ok";
  if (s === "correlated") return "warn";
  return "unknown";
}

/** Evidence grouped by role, in a stable order: what supports, what rules out, what is missing. */
export function groupEvidence(items: EvidenceItem[]) {
  return {
    supports: items.filter((i) => i.role === "supports"),
    rulesOut: items.filter((i) => i.role === "rules_out"),
    gaps: items.filter((i) => i.role === "gap"),
  };
}
