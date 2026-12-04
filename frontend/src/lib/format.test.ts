import { describe, expect, it } from "vitest";

import { burn, count, pct, pctValue } from "./format";

describe("format", () => {
  it("formats SLIs and error rates as percent (numbers from scenarios A and B)", () => {
    expect(pct(0.142)).toBe("14.2%");
    expect(pct(0.9993)).toBe("99.93%");
    expect(pct(0.0007)).toBe("0.07%");
    expect(pct(0.858)).toBe("85.8%");
  });

  it("formats burn rates with ×", () => {
    expect(burn(142)).toBe("142×");
    expect(burn(0.7)).toBe("0.7×");
    expect(burn(14.4)).toBe("14.4×");
    expect(burn(11.833)).toBe("11.8×");
  });

  it("formats values already in percent and counts", () => {
    expect(pctValue(98.36)).toBe("98.36%");
    expect(count(25758)).toBe("25,758");
  });

  it("shows 'no data' instead of 0 or 100% when there is no value (ET-07)", () => {
    expect(pct(null)).toBe("no data");
    expect(burn(undefined)).toBe("no data");
    expect(count(Number.NaN)).toBe("no data");
  });
});

describe("burn below 1×", () => {
  it("keeps two significant digits so it never reads as 0×", () => {
    expect(burn(0.06)).toBe("0.06×");
    expect(burn(0.01)).toBe("0.01×");
    expect(burn(0)).toBe("0×");
  });
});
