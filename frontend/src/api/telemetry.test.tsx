import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { onBackupPath } from "@/api/telemetry";
import { LiveBanners } from "@/components/LiveBanners";
import { RoleProvider } from "@/components/RoleProvider";

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("telemetry backup banner (14C-1)", () => {
  it("shows only when a live path failed over to the fixture store", () => {
    expect(onBackupPath({ mode: "failover", path_in_use: "fixture-db" })).toBe(
      true,
    );
    expect(onBackupPath({ mode: "failover", path_in_use: "live" })).toBe(false);
    expect(onBackupPath({ mode: "fixture", path_in_use: "fixture-db" })).toBe(
      false,
    );
    expect(onBackupPath(undefined)).toBe(false);
  });

  it("LiveBanners turns the banner on from /telemetry/status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (u: string) =>
        u.endsWith("/telemetry/status")
          ? json({
              mode: "failover",
              path_in_use: "fixture-db",
              last_error: "ConnectError",
            })
          : json({
              instance_id: "api1",
              app_version: "1.0.0",
              read_only: false,
            }),
      ),
    );
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <RoleProvider>
        <QueryClientProvider client={client}>
          <LiveBanners mockData={false} />
        </QueryClientProvider>
      </RoleProvider>,
    );
    expect(await screen.findByText(/backup/i)).toBeTruthy();
  });
});
