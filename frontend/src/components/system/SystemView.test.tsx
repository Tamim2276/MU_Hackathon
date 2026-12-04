import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AlertsResponse, SystemStatus } from "@/api/types";
import { RoleProvider } from "@/components/RoleProvider";
import alertsMock from "@/mocks/alerts.json";

import { SystemView, alertTone } from "./SystemView";

const alerts = alertsMock as AlertsResponse;
const status: SystemStatus = {
  instance_id: "api1",
  app_version: "1.0.0",
  event_store_writable: true,
  read_only: false,
  outbox: { depth: 1, oldest_age_s: 4 },
  worker_heartbeat_age_s: 3.2,
  worker: { healthy: true, heartbeat_age_s: 3.2 },
  self_slo: {
    window_minutes: 60,
    requests: 1200,
    errors: 3,
    availability: 0.9975,
    p95_ms: 50,
    objective: 0.99,
    p95_target_ms: 500,
    met: true,
  },
};

function json(body: unknown, s = 200): Response {
  return new Response(JSON.stringify(body), {
    status: s,
    headers: { "Content-Type": "application/json" },
  });
}

function renderView(fake: ReturnType<typeof vi.fn>) {
  vi.stubGlobal("fetch", fake);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <RoleProvider>
      <QueryClientProvider client={client}>
        <SystemView />
      </QueryClientProvider>
    </RoleProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("SystemView", () => {
  it("shows the three alerts with condition, window, recovery and fire/clear times", async () => {
    renderView(
      vi.fn(async (u: string) =>
        u.endsWith("/alerts") ? json(alerts) : json(status),
      ),
    );
    const table = await screen.findByRole("table", {
      name: "Alert definitions",
    });
    expect(within(table).getAllByRole("row")).toHaveLength(4);
    const stalled = within(table).getByText("worker_stalled").closest("tr")!;
    expect(within(stalled).getByText("resolved")).toBeTruthy();
    expect(within(stalled).getByText(/dead-man's switch/)).toBeTruthy();
    expect(within(stalled).getByText("2026-12-05 01:05:40 BST")).toBeTruthy(); // cleared, in BST
    expect(within(table).getByText("never fired")).toBeTruthy();
    expect(screen.getAllByText(/heartbeat stale/).length).toBeGreaterThan(0); // evidence shown
  });

  it("shows worker heartbeat, outbox and the own SLO", async () => {
    renderView(
      vi.fn(async (u: string) =>
        u.endsWith("/alerts") ? json(alerts) : json(status),
      ),
    );
    expect(await screen.findByText("alive")).toBeTruthy();
    expect(screen.getByText("3.2 s ago")).toBeTruthy();
    expect(screen.getByText("1 pending · oldest 4 s")).toBeTruthy();
    expect(screen.getByText("met")).toBeTruthy();
    expect(screen.getByText("availability 99.75%")).toBeTruthy();
  });

  it("says plainly when the API cannot be reached", async () => {
    renderView(
      vi.fn(async () =>
        json({ error: "HTTP_502", message: "Bad Gateway", detail: "" }, 502),
      ),
    );
    expect((await screen.findAllByRole("alert"))[0].textContent).toMatch(
      /Can't reach the API|Could not load/,
    );
  });

  it("colours alert states by meaning", () => {
    expect(alertTone("firing")).toBe("bad");
    expect(alertTone("resolved")).toBe("ok");
    expect(alertTone("ok")).toBe("unknown");
  });
});
