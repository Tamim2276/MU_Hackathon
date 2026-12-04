import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import DashboardPage from "./page";

describe("DashboardPage", () => {
  it("renders the product title", () => {
    render(<DashboardPage />);
    expect(
      screen.getByRole("heading", { name: "CHA-BAGAN OPS AI" }),
    ).toBeDefined();
  });
});
