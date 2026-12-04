import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StatusBadge } from "./StatusBadge";

describe("StatusBadge", () => {
  it("shows the word with an icon, so meaning never depends on colour alone", () => {
    const { container } = render(<StatusBadge tone="bad">STALLED</StatusBadge>);
    expect(screen.getByText("STALLED")).toBeDefined();
    expect(container.querySelector("svg")).not.toBeNull();
    expect(container.firstElementChild?.className).toContain("text-red-800");
  });

  it("uses a neutral style for unknown", () => {
    const { container } = render(
      <StatusBadge tone="unknown">unknown</StatusBadge>,
    );
    expect(container.firstElementChild?.className).toContain("text-slate-700");
  });
});
