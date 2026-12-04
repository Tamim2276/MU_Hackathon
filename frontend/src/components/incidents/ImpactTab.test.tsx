import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { HistoryEntry, Impact, IncidentDetail } from "@/api/types";
import { RoleProvider } from "@/components/RoleProvider";
import { ToastProvider } from "@/components/Toast";
import { buildSeverityPatch, latestImpact } from "@/lib/impact";
import { ROLE_STORAGE_KEY } from "@/lib/roles";
import historyMock from "@/mocks/history.json";
import incidentMock from "@/mocks/incident.json";

import {
  AmplificationCard,
  BlastRadiusCard,
  ImpactTab,
  times,
} from "./ImpactTab";

const history = historyMock as HistoryEntry[];
const incident = incidentMock as IncidentDetail;
const impactA = latestImpact(history)!.impact;

/** Corrected D: 3,600 failed of 32,400 attempts, 3 attempts per failed request, 1.08× load. */
const impactD: Impact = {
  ...impactA,
  user_visible_errors: 1200,
  user_visible_rate: 0.04,
  internal_rate: 0.12,
  attempts: 32400,
  failed_attempts: 3600,
  amplification: {
    rq_total: 32400,
    rq_retry: 2400,
    part1_factor: 3,
    failed_attempt_rate: 0.111111,
    attempts_per_failed_request: 3,
    load_amplification: 1.08,
    method: "envoy upstream_rq_total / upstream_rq_retry counters",
  },
  counters: ["MET-D2", "MET-D3"],
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderTab(
  fetchFake: ReturnType<typeof vi.fn>,
  role = "sre_oncall",
  inc = incident,
) {
  window.localStorage.setItem(ROLE_STORAGE_KEY, role);
  vi.stubGlobal("fetch", fetchFake);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <RoleProvider>
      <QueryClientProvider client={client}>
        <ToastProvider autoDismissMs={0}>
          <ImpactTab incident={inc} />
        </ToastProvider>
      </QueryClientProvider>
    </RoleProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("latestImpact", () => {
  it("reads level, reason and impact from the last impact_assessed event", () => {
    const a = latestImpact(history)!;
    expect(a.level).toBe("SEV-1");
    expect(a.reason).toMatch(/tier 1 fired: 1h 142x and 5m 142x/); // ET-34: names tier, windows, factor
    expect(a.impact.user_visible_errors).toBe(4260);
  });
  it("is null before any assessment", () => {
    expect(
      latestImpact(history.filter((e) => e.event_type !== "impact_assessed")),
    ).toBeNull();
  });
});

describe("AmplificationCard", () => {
  it("shows both readings and the counters (D: 3 / 11.11% / 3 / 1.08×)", () => {
    render(<AmplificationCard impact={impactD} runId="RUN-0004" />);
    expect(screen.getByText("3×")).toBeTruthy();
    expect(screen.getByText("11.11%")).toBeTruthy();
    expect(screen.getByText("1.08×")).toBeTruthy();
    expect(screen.getByText(/upstream_rq_retry 2,400/)).toBeTruthy();
    expect(
      screen.getByRole("link", { name: "MET-D2" }).getAttribute("href"),
    ).toBe("/evidence/RUN-0004/MET-D2");
  });
  it("keeps two decimals for multipliers", () => {
    expect(times(1.08)).toBe("1.08×");
    expect(times(null)).toBe("no data");
  });
});

describe("BlastRadiusCard", () => {
  it("lists off-path services separately and names one pod (E)", () => {
    render(
      <BlastRadiusCard
        impact={{
          ...impactA,
          radius: {
            ...impactA.radius,
            pods: ["payments-api-7c9-x4k2p"],
            off_edge: ["settlement-service"],
          },
        }}
      />,
    );
    expect(screen.getByText("payments-api-7c9-x4k2p")).toBeTruthy();
    const offPath = screen.getByText(/off the user path/).closest("div")!;
    expect(within(offPath).getByText("settlement-service")).toBeTruthy();
  });
});

describe("ImpactTab", () => {
  it("shows user-visible and internal side by side", async () => {
    renderTab(vi.fn(async () => json(history)));
    expect(
      await screen.findByRole("region", { name: "User-visible" }),
    ).toBeTruthy();
    expect(screen.getByRole("region", { name: "Internal" })).toBeTruthy();
    expect(screen.getAllByText("4,260").length).toBe(2);
  });

  it("says when impact is not assessed yet", async () => {
    renderTab(vi.fn(async () => json(history.slice(0, 2))));
    expect(
      await screen.findByText(/Impact has not been assessed yet/),
    ).toBeTruthy();
  });

  it("sends a severity change with its reason", async () => {
    const fetchFake = vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === "PATCH" ? json(incident) : json(history),
    );
    renderTab(fetchFake, "eng_manager");
    fireEvent.change(await screen.findByLabelText("New severity"), {
      target: { value: "SEV-2" },
    });
    fireEvent.change(screen.getByLabelText("Severity reason"), {
      target: { value: "only canary traffic hit" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Change severity" }));
    await waitFor(() =>
      expect(fetchFake.mock.calls.some(([, i]) => i?.method === "PATCH")).toBe(
        true,
      ),
    );
    const [url, init] = fetchFake.mock.calls.find(
      ([, i]) => i?.method === "PATCH",
    )!;
    expect(String(url)).toMatch(/\/incidents\/INC-0007$/);
    expect(JSON.parse(String((init as RequestInit).body))).toEqual({
      severity: "SEV-2",
      reason: "only canary traffic hit",
    });
  });

  it("disables the severity change for service_owner", async () => {
    renderTab(
      vi.fn(async () => json(history)),
      "service_owner",
    );
    const button = await screen.findByRole("button", {
      name: "Change severity",
    });
    expect((button as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("buildSeverityPatch", () => {
  it("needs a level, a different level and a reason", () => {
    expect(buildSeverityPatch("", "reason here", "SEV-1")).toHaveProperty(
      "error",
    );
    expect(buildSeverityPatch("SEV-1", "reason here", "SEV-1")).toEqual({
      error: "The severity is already SEV-1.",
    });
    expect(buildSeverityPatch("SEV-2", "no", "SEV-1")).toHaveProperty("error");
    expect(buildSeverityPatch("SEV-2", " canary only ", "SEV-1")).toEqual({
      body: { severity: "SEV-2", reason: "canary only" },
    });
  });
});
