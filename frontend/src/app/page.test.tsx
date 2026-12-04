import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import DashboardPage from "./page";

afterEach(() => vi.unstubAllEnvs());

describe("DashboardPage", () => {
  it("loads the live dashboard (mock mode)", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_MOCK", "1");
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={client}>
        <DashboardPage />
      </QueryClientProvider>,
    );
    expect(
      await screen.findByRole("heading", { name: "Dashboard" }),
    ).toBeDefined();
    expect(
      await screen.findByRole("region", { name: "Service payments-api" }),
    ).toBeDefined();
  });
});
