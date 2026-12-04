import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { RoleProvider } from "@/components/RoleProvider";
import { ToastProvider } from "@/components/Toast";
import { ROLE_STORAGE_KEY } from "@/lib/roles";
import runs from "@/mocks/runs.json";
import slo from "@/mocks/slo.json";

import { SloConfigEditor } from "./SloConfigEditor";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

// Scenario A on the same stored rows: 99.9% → burn 142×, 99% → burn 14.2×. Numbers only in tests.
function snapshot(
  version: number,
  objective: number,
  burnValue: number,
  tier1: boolean,
) {
  return {
    id: version,
    run_id: "RUN-0001",
    service: "payments-api",
    config_version: version,
    objective,
    sli: 0.858,
    error_rate: 0.142,
    totals: { seen: 30000, user_visible: 30000, user_visible_errors: 4260 },
    single_window_burn: { window: "5m", burn: burnValue },
    tiers: [
      {
        tier: 1,
        long: "1h",
        short: "5m",
        factor: 14.4,
        long_burn: burnValue,
        short_burn: burnValue,
        fired: tier1,
        action: "page",
      },
    ],
  };
}

function fakeApi() {
  return vi.fn(async (url: string, init: RequestInit) => {
    if (url.endsWith("/slo")) return json(slo);
    if (url.endsWith("/runs")) return json(runs);
    if (url.includes("/indicators?"))
      return json(snapshot(1, 0.999, 142, true));
    if (url.endsWith("/slo/payments-api") && init.method === "PATCH")
      return json({ config_version: 2 });
    if (url.endsWith("/indicators/recompute"))
      return json(snapshot(2, 0.99, 14.2, false));
    return json({ error: "NOT_FOUND", message: url, detail: "" }, 404);
  });
}

function renderEditor(role: string) {
  window.localStorage.setItem(ROLE_STORAGE_KEY, role);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <RoleProvider>
      <QueryClientProvider client={client}>
        <ToastProvider autoDismissMs={0}>
          <SloConfigEditor />
        </ToastProvider>
      </QueryClientProvider>
    </RoleProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("SloConfigEditor", () => {
  it("shows the stored objective, rules and the four-tier ladder", async () => {
    vi.stubGlobal("fetch", fakeApi());
    renderEditor("platform_engineer");
    expect(
      ((await screen.findByLabelText("Objective (%)")) as HTMLInputElement)
        .value,
    ).toBe("99.9");
    expect(screen.getByText("canary-route")).toBeDefined();
    const ladder = within(
      screen.getByRole("region", { name: "Burn-rate ladder" }),
    );
    expect(ladder.getAllByRole("row")).toHaveLength(5);
    expect(ladder.getByText("14.4×")).toBeDefined();
  });

  it("is read-only for roles without change_slo_config", async () => {
    vi.stubGlobal("fetch", fakeApi());
    renderEditor("sre_oncall");
    const input = (await screen.findByLabelText(
      "Objective (%)",
    )) as HTMLInputElement;
    expect(input.closest("fieldset")?.disabled).toBe(true);
    expect(screen.getByText(/held by platform_engineer/)).toBeDefined();
  });

  it("blocks an invalid objective before calling the API", async () => {
    const api = fakeApi();
    vi.stubGlobal("fetch", api);
    renderEditor("platform_engineer");
    fireEvent.change(await screen.findByLabelText("Objective (%)"), {
      target: { value: "100" },
    });
    fireEvent.change(screen.getByLabelText("Reason"), {
      target: { value: "testing the limit" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save and recompute" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(
      /above 0 and below 100/,
    );
    expect(api.mock.calls.some(([, init]) => init.method === "PATCH")).toBe(
      false,
    );
  });

  it("99.9% → 99% on the same stored rows: burn 142× → 14.2×, tier 1 no longer fires", async () => {
    const api = fakeApi();
    vi.stubGlobal("fetch", api);
    renderEditor("platform_engineer");
    fireEvent.change(await screen.findByLabelText("Objective (%)"), {
      target: { value: "99" },
    });
    fireEvent.change(screen.getByLabelText("Reason"), {
      target: { value: "show config change recompute" },
    });
    await screen.findByRole("option", { name: /RUN-0001/ });
    fireEvent.change(screen.getByLabelText("Run to recompute"), {
      target: { value: "RUN-0001" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save and recompute" }));

    const table = within(
      await screen.findByRole("table", { name: "Before and after" }),
    );
    const burnRow = table.getByText("Burn (5m)").closest("tr");
    expect(burnRow?.textContent).toContain("142×");
    expect(burnRow?.textContent).toContain("14.2×");
    expect(table.getByText("Tiers fired").closest("tr")?.textContent).toContain(
      "tier 1",
    );
    expect(
      table.getByText("Requests used (same stored rows)").closest("tr")
        ?.textContent,
    ).toBe("Requests used (same stored rows)3000030000");

    const patch = api.mock.calls.find(([, init]) => init.method === "PATCH");
    expect(JSON.parse(String(patch?.[1].body))).toEqual({
      objective: 0.99,
      reason: "show config change recompute",
    });
  });
});
