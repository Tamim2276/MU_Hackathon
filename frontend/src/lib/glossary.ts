/** One small glossary for the "?" tooltips in beginner mode (final plan, track 3, step 3). */
export const GLOSSARY = {
  SLI: "Service level indicator: the share of user requests that worked. 99.9% means 1 in 1,000 failed.",
  SLO: "Service level objective: the share of requests we promise will work, e.g. 99.9% over 30 days.",
  "error budget":
    "How many failures the promise still allows. When it is used up, users are getting a worse service than promised.",
  "burn rate":
    "How fast the error budget is being used. 1× uses it exactly over the whole period; 14× would use a month's budget in about two days.",
  severity:
    "How bad the incident is for users. SEV-1 is the worst: many users are hurt right now.",
  attribution:
    "Finding the cause: which change, pod or dependency made users fail, with the evidence for it.",
  NEEDS_REVIEW:
    "The AI could not prove a cause, so it did not guess. A person looks at the evidence and decides.",
  "autonomy level":
    "How much the AI may do alone. L0 only watches, L1 proposes, L2 acts after a person approves, L3 acts on safe, reversible steps and reports.",
  "idempotency key":
    "A unique id sent with an action. Sending the same request again with the same key never does the action twice.",
  rollback:
    "Putting the previous version or value back, so the system is as it was before the change.",
  verification:
    "After the fix, checking that users really recovered before the incident can be closed.",
  scenario:
    "A recorded incident (telemetry, logs, traces and changes) that the app replays as if it were happening now.",
  dataset:
    "Where the scenarios come from: the organisers' files, a set generated from a seed number, or a file you uploaded.",
  seed: "A number that makes the generator produce the same new incidents every time. Another seed gives different data.",
  "kill switch":
    "Stops every AI agent at once. Nothing is done automatically until it is turned off.",
} as const;

export type GlossaryTerm = keyof typeof GLOSSARY;
