import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { isActive, Nav, NAV_ITEMS, NavFallback } from "./Nav";

const pathname = vi.hoisted(() => ({ value: "/" }));
vi.mock("next/navigation", () => ({ usePathname: () => pathname.value }));

describe("Nav", () => {
  it("links to all eight pages", () => {
    render(<Nav />);
    expect(screen.getAllByRole("link")).toHaveLength(8);
    for (const item of NAV_ITEMS) {
      expect(
        screen.getByRole("link", { name: item.label }).getAttribute("href"),
      ).toBe(item.href);
    }
  });

  it("marks the current page, including sub-pages", () => {
    pathname.value = "/incidents/INC-0001";
    render(<Nav />);
    expect(
      screen
        .getByRole("link", { name: "Incidents" })
        .getAttribute("aria-current"),
    ).toBe("page");
    expect(
      screen
        .getByRole("link", { name: "Dashboard" })
        .getAttribute("aria-current"),
    ).toBeNull();
  });

  it("matches the dashboard only on /", () => {
    expect(isActive("/", "/")).toBe(true);
    expect(isActive("/", "/agent")).toBe(false);
    expect(isActive("/agent", "/agents")).toBe(false);
  });

  it("fallback shows the same links with nothing marked current", () => {
    render(<NavFallback />);
    const links = screen.getAllByRole("link");
    expect(links).toHaveLength(8);
    expect(links.every((l) => l.getAttribute("aria-current") === null)).toBe(
      true,
    );
  });
});
