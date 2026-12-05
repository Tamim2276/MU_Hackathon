import { describe, expect, it } from "vitest";

import { INCIDENT_STATUSES } from "@/api/types";

import {
  causeText,
  currentStep,
  detectedRate,
  doNow,
  failingText,
  planText,
  STEPS,
} from "./story";

describe("incident story (final plan, track 3)", () => {
  it("maps every status to a step, closed = all done", () => {
    expect(currentStep("DETECTED", false)).toBe(0);
    expect(currentStep("NEEDS_REVIEW", false)).toBe(1);
    expect(currentStep("PLANNING", false)).toBe(3);
    expect(currentStep("AWAITING_APPROVAL", false)).toBe(4);
    expect(currentStep("VERIFYING", false)).toBe(5);
    expect(currentStep("RESOLVED", true)).toBe(STEPS.length);
    expect(currentStep("RESOLVED", false)).toBe(STEPS.length); // RESOLVED = closed
    for (const s of INCIDENT_STATUSES) {
      const at = currentStep(s, false);
      expect(at).toBeGreaterThanOrEqual(0);
      expect(at).toBeLessThanOrEqual(STEPS.length);
    }
  });

  it("chooses one next action from the status", () => {
    const base = { service: "payments-api", closed_at: null };
    expect(
      doNow({ ...base, status: "AWAITING_APPROVAL" }).action,
    ).toMatchObject({
      label: "Approve the fix",
      tab: "Plan & actions",
      permission: "approve_action",
    });
    expect(doNow({ ...base, status: "EXECUTING" }).title).toBe(
      "Wait: the fix is being applied",
    );
    expect(doNow({ ...base, status: "EXECUTING" }).waiting).toBe(true);
    // the flow found in a live run: each step that needs a person gets a button, never "wait"
    expect(doNow({ ...base, status: "ATTRIBUTED" }).action).toMatchObject({
      label: "Prepare the fix plan",
      run: "propose",
    });
    expect(doNow({ ...base, status: "EXECUTING" }, []).action?.label).toBe(
      "Run the fix",
    );
    expect(
      doNow({ ...base, status: "EXECUTING" }, [{ status: "applied" }]).waiting,
    ).toBe(true);
    expect(doNow({ ...base, status: "VERIFYING" }, [], false).waiting).toBe(
      true,
    );
    expect(
      doNow({ ...base, status: "VERIFYING" }, [], true).action?.label,
    ).toBe("Close the incident");
    expect(doNow({ ...base, status: "RESOLVED" }).title).toMatch(/closed/);
    expect(doNow({ ...base, status: "NEEDS_REVIEW" }).action?.tab).toBe(
      "Cause",
    );
    expect(
      doNow({ ...base, status: "RESOLVED", closed_at: "2026-12-05T00:00:00Z" })
        .title,
    ).toMatch(/closed/);
    for (const s of INCIDENT_STATUSES)
      expect(doNow({ ...base, status: s }).title.length).toBeGreaterThan(0);
  });

  it("says the cause, the plan and the failure in plain words from the data", () => {
    expect(
      causeText({
        decision: "ATTRIBUTED",
        object_kind: "DestinationRule",
        object_name: "svc-x",
        changes: [{ field: "maxConnections", previous: "100", current: "10" }],
        cause_kind: "change",
        reason: "",
      }),
    ).toBe(
      "A change to DestinationRule svc-x: maxConnections went from 100 to 10.",
    );
    expect(
      causeText({
        decision: "NEEDS_REVIEW",
        object_kind: null,
        object_name: null,
        changes: [],
        cause_kind: "none",
        reason: "",
      }),
    ).toMatch(/did not guess/);
    expect(causeText(undefined)).toMatch(/not proposed/);
    expect(
      planText([
        {
          status: "proposed",
          actions: [
            {
              type: "set_field",
              target: "svc-x",
              params: { field: "maxConnections", value: "100" },
            },
            { type: "observe", target: "svc-x", params: {} },
          ],
        },
      ]),
    ).toBe("Set field on svc-x: set maxConnections to 100 (+1 more step).");
    expect(planText([])).toBe("No fix plan yet.");
    expect(failingText(0.142, "svc-x")).toBe(
      "14% of requests to svc-x are failing",
    );
    expect(failingText(0.0123, "svc-x")).toBe(
      "1.2% of requests to svc-x are failing",
    );
    expect(failingText(null, "svc-x")).toBeNull();
    expect(
      detectedRate("svc-x user-visible errors 14.2% (burn 142x)"),
    ).toBeCloseTo(0.142);
    expect(detectedRate("no number here")).toBeNull();
  });
});
