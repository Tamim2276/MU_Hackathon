import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { IncidentDetail, IndicatorSnapshot, Run } from "@/api/types";
import { RoleProvider } from "@/components/RoleProvider";
import incidentMock from "@/mocks/incident.json";
import indicatorMock from "@/mocks/indicators.json";
import runsMock from "@/mocks/runs.json";

import { IncidentDetailView, defaultTab } from "./IncidentDetailView";

// Ragib's graph has its own tests; here it only has to be placed on the page.
vi.mock("@/components/agent/flow/AgentFlowGraph", () => ({
  AgentFlowGraph: ({ incidentId }: { incidentId: string }) => (
    <div data-testid="agent-flow-graph">{incidentId}</div>
  ),
}));
import { IncidentHeader, modelText } from "./IncidentHeader";
import {
  BurnTable,
  ExclusionsTable,
  IndicatorCard,
  pathsText,
} from "./OverviewTab";

const incident = incidentMock as IncidentDetail;
const snapshot = indicatorMock as unknown as IndicatorSnapshot;
const runs = runsMock as Run[];

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderView(fetchFake: ReturnType<typeof vi.fn>, id = "INC-0007") {
  vi.stubGlobal("fetch", fetchFake);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <RoleProvider>
      <QueryClientProvider client={client}>
        <IncidentDetailView id={id} />
      </QueryClientProvider>
    </RoleProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("IncidentHeader", () => {
  it("shows status, severity with reason, run with scenario + reading, autonomy and model", () => {
    render(<IncidentHeader incident={incident} run={runs[1]} />);
    expect(screen.getByText("AWAITING_APPROVAL")).toBeTruthy();
    expect(screen.getByText("SEV-1")).toBeTruthy();
    expect(screen.getByText(/tier 1 fired: 1h 142x/)).toBeTruthy();
    expect(screen.getByText(/scenario A · corrected reading/)).toBeTruthy();
    expect(screen.getByText("L2")).toBeTruthy();
    expect(screen.getByText("gemini-3.8-live")).toBeTruthy();
  });

  it("names the fallback model and a default autonomy level", () => {
    expect(
      modelText({
        state: null,
        ai_status: "degraded",
        answered_by: "qwen2.5:7b",
        fallback_from: "gemini_live",
      }),
    ).toBe("qwen2.5:7b (fallback from gemini_live)");
    expect(
      modelText({
        state: null,
        ai_status: null,
        answered_by: null,
        fallback_from: null,
      }),
    ).toBe("no AI step recorded yet");
    render(
      <IncidentHeader
        incident={{ ...incident, autonomy_level: null }}
        run={undefined}
      />,
    );
    expect(screen.getByText("default (config/agent.yaml)")).toBeTruthy();
  });

  it("shows escalation reasons", () => {
    render(
      <IncidentHeader
        incident={{
          ...incident,
          status: "ESCALATED",
          escalation_reasons: ["guard refused"],
        }}
        run={undefined}
      />,
    );
    expect(screen.getByRole("status").textContent).toContain("guard refused");
  });
});

describe("Overview", () => {
  it("exclusions table shows removed count and SLI without each rule (ET-100)", () => {
    render(<ExclusionsTable rows={snapshot.exclusions ?? []} seen={30000} />);
    const row = screen.getByText("canary-route").closest("tr")!;
    expect(within(row).getByText("4,242")).toBeTruthy();
    expect(within(row).getByText("85.8%")).toBeTruthy();
  });

  it("burn table names both windows and marks fired tiers", () => {
    const tiers = [
      { ...snapshot.tiers[0], long_burn: 142, short_burn: 142, fired: true },
      snapshot.tiers[1],
    ];
    render(<BurnTable tiers={tiers} assumption={snapshot.assumption} />);
    expect(screen.getByText("1h / 5m")).toBeTruthy();
    expect(screen.getByText("6h / 30m")).toBeTruthy();
    expect(screen.getByText("fired → page")).toBeTruthy();
    expect(screen.getByText(/Assumption: sustained/)).toBeTruthy();
    // the clean-prior reading is shown beside it
    expect(screen.getByText("Long burn (clean_prior)")).toBeTruthy();
    expect(screen.getByText("0.06×")).toBeTruthy();
  });

  it("indicator card shows SLI, budget and whether both paths agree", () => {
    render(<IndicatorCard s={snapshot} />);
    expect(screen.getByText("99.93%")).toBeTruthy();
    expect(screen.getByText("0.01%")).toBeTruthy();
    expect(pathsText(snapshot)).toBe("metrics path SLI 99.93% — agrees");
  });

  it("no data is never shown as 100%", () => {
    render(<IndicatorCard s={{ ...snapshot, no_data: true, sli: null }} />);
    expect(screen.getByText(/no data in the window/)).toBeTruthy();
    expect(screen.queryByText("100%")).toBeNull();
  });
});

describe("IncidentDetailView", () => {
  it("loads the incident and its indicator, and switches tabs", async () => {
    const fetchFake = vi.fn(async (url: string) => {
      if (url.includes("/indicators?")) return json(snapshot);
      if (url.endsWith("/runs")) return json(runs);
      if (url.endsWith("/plans") || url.endsWith("/executions"))
        return json([]);
      if (url.includes("/evidence") || url.includes("/history"))
        return json({ error: "NOT_FOUND", message: "none", detail: "" }, 404);
      return json(incident);
    });
    renderView(fetchFake);
    expect(
      await screen.findByRole("heading", { name: "INC-0007" }),
    ).toBeTruthy();
    // beginner view: the story first, the expert tabs behind "Show details"
    expect(
      screen.getByRole("region", { name: "What should I do now?" }).textContent,
    ).toContain("Approve the fix");
    expect(screen.queryByRole("tab", { name: "Overview" })).toBeNull();
    expect(screen.getByTestId("agent-flow-graph").textContent).toBe("INC-0007");
    fireEvent.click(
      screen.getByRole("button", { name: "Show details (for experts)" }),
    );
    // AWAITING_APPROVAL opens on the Plan tab (where the next human step is)
    expect(
      screen
        .getByRole("tab", { name: "Plan & actions" })
        .getAttribute("aria-selected"),
    ).toBe("true");
    fireEvent.click(screen.getByRole("tab", { name: "Overview" }));
    expect(
      await screen.findByText("What each exclusion rule removed"),
    ).toBeTruthy();
    expect(
      fetchFake.mock.calls.some(([u]) =>
        String(u).endsWith("/indicators?run_id=RUN-0001&service=payments-api"),
      ),
    ).toBe(true);
    fireEvent.click(screen.getByRole("tab", { name: "Cause" }));
    expect(
      screen.getByRole("tab", { name: "Cause" }).getAttribute("aria-selected"),
    ).toBe("true");
  });

  it("shows a 404 without substituting another incident", async () => {
    renderView(
      vi.fn(async (url: string) =>
        url.endsWith("/runs")
          ? json(runs)
          : json(
              {
                error: "NOT_FOUND",
                message: "incident INC-9999 not found",
                detail: "",
              },
              404,
            ),
      ),
      "INC-9999",
    );
    expect((await screen.findByRole("alert")).textContent).toContain(
      "incident INC-9999 not found",
    );
  });
});

describe("defaultTab", () => {
  it("opens where the next human step is", () => {
    expect(defaultTab("DETECTED")).toBe("Overview");
    expect(defaultTab("NEEDS_REVIEW")).toBe("Cause");
    expect(defaultTab("AWAITING_APPROVAL")).toBe("Plan & actions");
    expect(defaultTab("EXECUTING")).toBe("Plan & actions");
    expect(defaultTab("VERIFYING")).toBe("Verify & close");
    expect(defaultTab("RESOLVED")).toBe("Verify & close");
  });
});
