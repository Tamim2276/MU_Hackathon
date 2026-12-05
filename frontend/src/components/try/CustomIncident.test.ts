import { describe, expect, it } from "vitest";

import type { CustomProblem } from "@/api/datasets";
import problems from "@/mocks/custom-problems.json";

import {
  directionProblem,
  objectNameFor,
  withProblem,
  withService,
} from "./CustomIncident";

const list = problems as CustomProblem[];
const byId = (id: string) => list.find((p) => p.id === id);

const base = {
  name: "My test",
  service: "ledger-service",
  problem: "",
  error_percent: 12,
  starts_after_seconds: 60,
  requests_per_second: 100,
  change: {
    object_kind: "",
    object_name: "ledger-service",
    field: "",
    previous_value: "100",
    current_value: "10",
    author: "someone@example.com",
    message: "tune the connection pool",
  },
};

describe("custom incident form: values follow the chosen problem", () => {
  it("switching from a 'lowered' problem to 'retries raised' makes the value go up", () => {
    const pool = withProblem(base, byId("pool_connections_lowered"));
    expect([pool.change.previous_value, pool.change.current_value]).toEqual([
      "100",
      "10",
    ]);
    const retries = withProblem(pool, byId("retries_raised"));
    expect(retries.change.object_kind).toBe("VirtualService");
    expect(retries.change.field).toBe("http[].retries.attempts");
    const before = Number(retries.change.previous_value);
    const after = Number(retries.change.current_value);
    expect(after).toBeGreaterThan(before);
  });

  it("every problem's example values pass its own direction check", () => {
    for (const p of list) {
      const b = withProblem(base, p);
      expect(
        directionProblem(
          p.direction,
          b.change.previous_value,
          b.change.current_value,
        ),
      ).toBeNull();
    }
  });

  it("a number moving the wrong way is refused with a plain message; text values are left alone", () => {
    expect(directionProblem("up", "100", "10")).toMatch(
      /must be higher than 100/,
    );
    expect(directionProblem("down", "10", "100")).toMatch(
      /must be lower than 10/,
    );
    expect(directionProblem("down", "10s", "30s")).toMatch(/lower/);
    expect(directionProblem("down", "10s", "1s")).toBeNull();
    expect(directionProblem("changed", "v1", "v2")).toBeNull();
    expect(directionProblem("any", "off", "on")).toBeNull();
  });
});

describe("custom incident form: the changed object follows the service", () => {
  it("picking another service moves the change to that service's object", () => {
    const pool = withProblem(base, byId("pool_connections_lowered"));
    const kyc = withService(pool, "kyc-service");
    expect(kyc.service).toBe("kyc-service");
    expect(kyc.change.object_name).toBe("kyc-service");
  });

  it("a canary problem is on the service's canary subset object, whichever order you choose in", () => {
    expect(objectNameFor("canary_version_changed", "ledger-service")).toBe(
      "ledger-service-canary",
    );
    const canary = withProblem(base, byId("canary_version_changed"));
    expect(canary.change.object_name).toBe("ledger-service-canary");
    expect(withService(canary, "kyc-service").change.object_name).toBe(
      "kyc-service-canary",
    );
    const back = withProblem(canary, byId("retries_raised"));
    expect(back.change.object_name).toBe("ledger-service");
  });
});
