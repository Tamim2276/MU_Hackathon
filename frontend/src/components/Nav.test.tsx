import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ADVANCED_ITEMS, isActive, Nav, NAV_ITEMS, NavFallback } from "./Nav";

const pathname = vi.hoisted(() => ({ value: "/" }));
vi.mock("next/navigation", () => ({ usePathname: () => pathname.value }));

describe("Nav", () => {
  it("shows the four beginner pages and keeps the rest under Advanced", () => {
    pathname.value = "/";
    render(<Nav />);
    expect(NAV_ITEMS.map((i) => i.label)).toEqual([
      "Home",
      "Try it",
      "Incidents",
      "Agent",
    ]);
    expect(screen.getAllByRole("link")).toHaveLength(4);
    fireEvent.click(screen.getByRole("button", { name: /Advanced/ }));
    const menu = screen.getByRole("list", { name: "Advanced" });
    for (const item of ADVANCED_ITEMS) {
      expect(
        screen.getByRole("link", { name: item.label }).getAttribute("href"),
      ).toBe(item.href);
    }
    expect(menu.textContent).toContain("Releases");
  });

  it("marks the current page, including sub-pages and advanced pages", () => {
    pathname.value = "/incidents/INC-0001";
    const { unmount } = render(<Nav />);
    expect(
      screen
        .getByRole("link", { name: "Incidents" })
        .getAttribute("aria-current"),
    ).toBe("page");
    expect(
      screen.getByRole("link", { name: "Home" }).getAttribute("aria-current"),
    ).toBeNull();
    unmount();
    pathname.value = "/system";
    render(<Nav />);
    expect(
      screen.getByRole("button", { name: /Advanced: System/ }),
    ).toBeTruthy();
  });

  it("matches home only on /", () => {
    expect(isActive("/", "/")).toBe(true);
    expect(isActive("/", "/agent")).toBe(false);
    expect(isActive("/agent", "/agents")).toBe(false);
  });

  it("fallback renders the same main links", () => {
    render(<NavFallback />);
    expect(screen.getAllByRole("link")).toHaveLength(NAV_ITEMS.length);
  });
});
