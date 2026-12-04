import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Run } from "@/api/types";
import { RoleProvider } from "@/components/RoleProvider";
import { ToastProvider } from "@/components/Toast";
import { ROLE_STORAGE_KEY } from "@/lib/roles";
import runsMock from "@/mocks/runs.json";
import scenariosMock from "@/mocks/scenarios.json";

import { progressPct } from "./RunsTable";
import { ScenarioRunner } from "./ScenarioRunner";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** Live-mode fetch fake: GET /scenarios, GET /runs, POST /runs. */
function fakeApi() {
  return vi.fn(async (url: string, init: RequestInit) => {
    if (url.endsWith("/scenarios")) return json(scenariosMock);
    if (url.endsWith("/runs") && init.method === "POST")
      return json({ ...runsMock[0], id: "RUN-0003" }, 201);
    if (url.endsWith("/runs")) return json(runsMock);
    return json({ error: "NOT_FOUND", message: "no", detail: "" }, 404);
  });
}

function renderRunner() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <RoleProvider>
      <QueryClientProvider client={client}>
        <ToastProvider autoDismissMs={0}>
          <ScenarioRunner />
        </ToastProvider>
      </QueryClientProvider>
    </RoleProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("ScenarioRunner", () => {
  it("groups the scenarios and defaults to the corrected reading at 10×", async () => {
    vi.stubGlobal("fetch", fakeApi());
    renderRunner();
    const part1 = await screen.findByRole("region", {
      name: /Part I — scenarios A–H/,
    });
    expect(within(part1).getAllByRole("listitem")).toHaveLength(8);
    expect(screen.getByRole("region", { name: /variants/ })).toBeDefined();
    expect((screen.getByLabelText("Reading") as HTMLSelectElement).value).toBe(
      "corrected",
    );
    expect((screen.getByLabelText("Speed") as HTMLSelectElement).value).toBe(
      "10",
    );
  });

  it("replays with the chosen reading and speed, sent with the acting role", async () => {
    const api = fakeApi();
    vi.stubGlobal("fetch", api);
    renderRunner();
    fireEvent.change(await screen.findByLabelText("Speed"), {
      target: { value: "30" },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Replay B" }));

    await screen.findByText(/RUN-0003 started/);
    const post = api.mock.calls.find(([, init]) => init.method === "POST");
    expect(post?.[1].body).toBe(
      JSON.stringify({ scenario: "B", reading: "corrected", speed: 30 }),
    );
    expect((post?.[1].headers as Record<string, string>)["X-Role"]).toBe(
      "sre_oncall",
    );
  });

  it("advanced scenarios use their own reading", async () => {
    const api = fakeApi();
    vi.stubGlobal("fetch", api);
    renderRunner();
    fireEvent.click(await screen.findByRole("button", { name: "Replay I" }));
    await screen.findByText(/started/);
    const post = api.mock.calls.find(([, init]) => init.method === "POST");
    expect(JSON.parse(String(post?.[1].body)).reading).toBe("advanced");
  });

  it("disables replay for roles without replay_scenario and says who has it", async () => {
    window.localStorage.setItem(ROLE_STORAGE_KEY, "service_owner");
    vi.stubGlobal("fetch", fakeApi());
    renderRunner();
    const button = await screen.findByRole("button", { name: "Replay A" });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    expect(
      screen.getByText(/held by sre_oncall, platform_engineer/),
    ).toBeDefined();
  });

  it("shows the API's error in a toast when the replay fails (mock mode has no POST)", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_MOCK", "1");
    renderRunner();
    fireEvent.click(await screen.findByRole("button", { name: "Replay A" }));
    await waitFor(() =>
      expect(screen.getByRole("alert").textContent).toContain(
        "NOT_FOUND (404)",
      ),
    );
  });

  it("lists runs with the scenario clock in BST and progress", async () => {
    vi.stubGlobal("fetch", fakeApi());
    renderRunner();
    const runs = within(await screen.findByRole("region", { name: "Runs" }));
    expect(await runs.findByText("RUN-0002")).toBeDefined();
    expect(runs.getByText("02:03:30 BST")).toBeDefined();
    expect(runs.getByText("70%")).toBeDefined();
  });
});

describe("progressPct", () => {
  const base = runsMock[0] as Run;
  it("is 0 before the clock starts and capped at 100", () => {
    expect(progressPct({ ...base, clock_at: null })).toBe(0);
    expect(progressPct({ ...base, clock_at: "2026-12-02T21:00:00Z" })).toBe(
      100,
    );
  });
});

describe("RunsTable incident links", () => {
  it("links each run to the incidents it opened", async () => {
    const { RunsTable, incidentsOf } = await import("./RunsTable");
    const runs = (await import("@/mocks/runs.json"))
      .default as unknown as import("@/api/types").Run[];
    const incidents = [
      {
        id: "INC-0001",
        run_id: runs[0].id,
        service: "payments-api",
        summary: "x",
        status: "DETECTED",
        severity: "SEV-1",
        opened_at: null,
        updated_at: null,
      },
      {
        id: "INC-0002",
        run_id: "RUN-9999",
        service: "payments-api",
        summary: "y",
        status: "DETECTED",
        severity: "SEV-2",
        opened_at: null,
        updated_at: null,
      },
    ] as import("@/api/types").IncidentSummary[];
    expect(incidentsOf(runs[0].id, incidents).map((i) => i.id)).toEqual([
      "INC-0001",
    ]);
    const { render: r, screen: s } = await import("@testing-library/react");
    r(<RunsTable runs={runs} incidents={incidents} />);
    expect(s.getByRole("link", { name: /INC-0001/ }).getAttribute("href")).toBe(
      "/incidents/INC-0001",
    );
    expect(s.queryByRole("link", { name: /INC-0002/ })).toBeNull();
  });
});
