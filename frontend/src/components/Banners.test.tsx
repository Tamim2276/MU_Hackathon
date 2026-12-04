import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Banners } from "./Banners";

describe("Banners", () => {
  it("renders nothing when the platform is healthy", () => {
    const { container } = render(<Banners />);
    expect(container.innerHTML).toBe("");
  });

  it("shows the red READ-ONLY alert", () => {
    render(<Banners readOnly />);
    expect(screen.getByRole("alert").textContent).toContain("READ-ONLY");
  });

  it("shows backup telemetry and AI degraded together", () => {
    render(<Banners telemetryBackup aiDegraded />);
    const texts = screen.getAllByRole("status").map((el) => el.textContent);
    expect(texts.some((t) => t?.includes("backup path"))).toBe(true);
    expect(texts.some((t) => t?.includes("AI degraded"))).toBe(true);
  });

  it("labels mock data clearly", () => {
    render(<Banners mockData />);
    expect(screen.getByRole("status").textContent).toContain("MOCK DATA");
  });
});
