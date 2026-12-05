import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { DashboardSummary } from "@/api/types";
import mock from "@/mocks/dashboard-summary.json";

import { DashboardView } from "./DashboardView";

const A = mock as DashboardSummary; // scenario A tile from BUILD_PLAN 6.5

const EMPTY: DashboardSummary = {
  generated_at: "2026-12-02T20:05:00Z",
  telemetry_path: null,
  read_only: null,
  ai_status: null,
  services: [],
  incidents: { "SEV-1": 0, "SEV-2": 0, "SEV-3": 0, UNATTRIBUTED: 0 },
  platform: {
    worker: { healthy: null, heartbeat_age_s: null },
    outbox: { depth: null, oldest_age_s: null },
    actions: { succeeded: null, failed: null },
    api: { request_rate_per_s: null, p95_ms: null },
  },
  alerts: [],
};

describe("DashboardView (14B-1)", () => {
  it("shows user-visible errors, burn with both window names and the tier fired", () => {
    render(<DashboardView data={A} />);
    const tile = within(
      screen.getByRole("region", { name: "Service payments-api" }),
    );
    expect(tile.getByText("14.2%")).toBeDefined();
    expect(tile.getByText(/5m \/\s*1h/)).toBeDefined();
    // beginner mode (default): one plain sentence on top
    expect(
      tile.getByText(/14% of requests to payments-api are failing/),
    ).toBeDefined();
    expect(tile.getByText("142× / 142×")).toBeDefined();
    expect(tile.getByText("tier 1 fired")).toBeDefined();
    expect(tile.getByText("98.36%")).toBeDefined();
  });

  it("lists every exclusion rule with the requests it removed (ET-100)", () => {
    const data: DashboardSummary = {
      ...A,
      services: [
        {
          ...A.services[0],
          excluded: {
            "canary-route": 4242,
            "mesh-local-rate-limit": 0,
            "retried-attempt": 0,
          },
        },
      ],
    };
    render(<DashboardView data={data} />);
    const table = within(screen.getByRole("table"));
    expect(table.getByText("canary-route")).toBeDefined();
    expect(table.getByText("4,242 requests")).toBeDefined();
    expect(table.getAllByText("0 requests")).toHaveLength(2);
  });

  it("shows incidents by severity and firing alerts in BST", () => {
    render(<DashboardView data={A} />);
    expect(
      screen.getByRole("link", { name: "1 SEV-1" }).getAttribute("href"),
    ).toBe("/incidents?severity=SEV-1");
    const alerts = within(screen.getByRole("region", { name: "Alerts" }));
    expect(alerts.getByText("Alerts (1 firing)")).toBeDefined();
    expect(alerts.getByText("firing")).toBeDefined();
    expect(alerts.getByText("since 02:04:30 BST")).toBeDefined();
  });

  it("says 'unknown' for platform values that are not reported yet, never 'healthy'", () => {
    render(<DashboardView data={EMPTY} />);
    const panel = within(
      screen.getByRole("region", { name: "Platform health" }),
    );
    expect(panel.getAllByText("unknown")).toHaveLength(4);
    expect(panel.queryByText(/healthy/)).toBeNull();
  });

  it("points a newcomer to Try it when nothing is watched yet", () => {
    render(<DashboardView data={EMPTY} />);
    expect(screen.getByText(/Nothing is being watched yet/)).toBeDefined();
    expect(
      screen.getByRole("link", { name: "Try it" }).getAttribute("href"),
    ).toBe("/try");
    expect(
      screen.getByRole("region", { name: "New here?" }).textContent,
    ).toContain("Try it in 3 steps");
  });
});
