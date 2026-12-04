import { describe, expect, it } from "vitest";

import type { SloConfigView } from "@/api/types";
import slo from "@/mocks/slo.json";

import { buildPatch, formFrom } from "./sloForm";

const config = slo as SloConfigView;
const form = () => ({
  ...formFrom(config, "payments-api"),
  reason: "judges asked for 99%",
});

describe("SLO config form", () => {
  it("starts from the stored values (99.9%, 30 days, all rules on)", () => {
    const f = formFrom(config, "payments-api");
    expect(f.objectivePct).toBe("99.9");
    expect(f.windowDays).toBe("30");
    expect(Object.values(f.exclusions).every(Boolean)).toBe(true);
  });

  it.each(["100", "0", "-1", "150", "abc", ""])(
    "rejects objective %s (must be strictly between 0 and 100%%)",
    (v) => {
      const { patch, errors } = buildPatch(
        { ...form(), objectivePct: v },
        config,
        "payments-api",
      );
      expect(patch).toBeNull();
      expect(errors[0]).toMatch(/Objective/);
    },
  );

  it("requires a reason", () => {
    const { errors } = buildPatch(
      { ...form(), objectivePct: "99", reason: " " },
      config,
      "payments-api",
    );
    expect(errors.some((e) => e.includes("reason"))).toBe(true);
  });

  it("sends only what changed, objective as a ratio", () => {
    const { patch } = buildPatch(
      { ...form(), objectivePct: "99" },
      config,
      "payments-api",
    );
    expect(patch).toEqual({ objective: 0.99, reason: "judges asked for 99%" });
  });

  it("sends exclusion toggles and the assumption when changed", () => {
    const f = form();
    const { patch } = buildPatch(
      {
        ...f,
        assumption: "clean_prior",
        exclusions: { ...f.exclusions, "canary-route": false },
      },
      config,
      "payments-api",
    );
    expect(patch).toEqual({
      long_window_assumption: "clean_prior",
      exclusions: { "canary-route": false },
      reason: "judges asked for 99%",
    });
  });

  it("says when nothing changed", () => {
    expect(buildPatch(form(), config, "payments-api").errors).toEqual([
      "Nothing changed.",
    ]);
  });
});
