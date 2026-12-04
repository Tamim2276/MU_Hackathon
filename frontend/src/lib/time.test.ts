import { describe, expect, it } from "vitest";

import { ageFrom, toBst, toBstDateTime } from "./time";

describe("time", () => {
  it("shows UTC as Bangladesh time (A2 test from the plan)", () => {
    expect(toBst("2026-12-02T20:01:00Z")).toBe("02:01:00 BST");
  });

  it("treats +06:00 and UTC forms of the same instant the same (ET-14)", () => {
    expect(toBst("2026-12-03T02:01:00+06:00")).toBe(
      toBst("2026-12-02T20:01:00+00:00"),
    );
  });

  it("rolls the date over midnight", () => {
    expect(toBstDateTime("2026-12-02T20:05:00Z")).toBe(
      "2026-12-03 02:05:00 BST",
    );
  });

  it("never invents a time for missing or invalid input", () => {
    expect(toBst(null)).toBe("—");
    expect(toBst("not a date")).toBe("—");
    expect(toBstDateTime(undefined)).toBe("—");
  });

  it("formats ages against a given clock", () => {
    const now = new Date("2026-12-02T20:05:00Z");
    expect(ageFrom("2026-12-02T19:55:00Z", now)).toBe("10 min ago");
    expect(ageFrom("2026-12-02T20:04:30Z", now)).toBe("30 s ago");
    expect(ageFrom("2026-11-27T20:05:00Z", now)).toBe("5 d ago");
  });
});
