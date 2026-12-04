import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { IncidentSummary, Run } from "@/api/types";
import { RoleProvider } from "@/components/RoleProvider";
import { incidentsPath, severityTone, statusTone } from "@/lib/incidents";
import incidentsMock from "@/mocks/incidents.json";
import runsMock from "@/mocks/runs.json";

import { IncidentList, filtersFromQuery, incidentAge } from "./IncidentList";

const incidents = incidentsMock as IncidentSummary[];
const runs = runsMock as Run[];

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderList(fetchFake: ReturnType<typeof vi.fn>) {
  vi.stubGlobal("fetch", fetchFake);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <RoleProvider>
      <QueryClientProvider client={client}>
        <IncidentList />
      </QueryClientProvider>
    </RoleProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
}));

describe("filtersFromQuery", () => {
  it("reads dashboard links like ?severity=SEV-1", () => {
    expect(
      filtersFromQuery(new URLSearchParams("severity=SEV-1&run_id=RUN-0002")),
    ).toEqual({
      status: "",
      severity: "SEV-1",
      service: "",
      run_id: "RUN-0002",
    });
    expect(filtersFromQuery(null).severity).toBe("");
  });
});

describe("incidentsPath", () => {
  it("sends only the filters that are set", () => {
    expect(
      incidentsPath({ status: "", severity: "", service: "", run_id: "" }),
    ).toBe("/incidents");
    expect(
      incidentsPath({
        status: "NEEDS_REVIEW",
        severity: "SEV-1",
        service: " payments-api ",
        run_id: "",
      }),
    ).toBe(
      "/incidents?status=NEEDS_REVIEW&severity=SEV-1&service=payments-api",
    );
  });
});

describe("tones", () => {
  it("colours severity and status by meaning", () => {
    expect(severityTone("SEV-1")).toBe("bad");
    expect(severityTone("SEV-2")).toBe("warn");
    expect(severityTone("UNATTRIBUTED")).toBe("unknown");
    expect(severityTone(null)).toBe("unknown");
    expect(statusTone("RESOLVED")).toBe("ok");
    expect(statusTone("ESCALATED")).toBe("bad");
    expect(statusTone("AWAITING_APPROVAL")).toBe("warn");
    expect(statusTone("ATTRIBUTING")).toBe("info");
  });
});

describe("incidentAge", () => {
  it("measures age on the run's scenario clock, not the wall clock", () => {
    // RUN-0001 clock 20:06:00, opened 20:04:30 -> 1 min
    expect(incidentAge(incidents[0], runs)).toBe("1 min ago");
  });
  it("shows a dash when the run clock is unknown", () => {
    expect(incidentAge({ ...incidents[0], run_id: "RUN-9999" }, runs)).toBe(
      "—",
    );
  });
});

describe("IncidentList", () => {
  it("lists incidents with links, BST times and severity words", async () => {
    renderList(
      vi.fn(async (url: string) =>
        url.includes("/runs") ? json(runs) : json(incidents),
      ),
    );
    const link = await screen.findByRole("link", { name: "INC-0007" });
    expect(link.getAttribute("href")).toBe("/incidents/INC-0007");
    expect(screen.getAllByText("SEV-1").length).toBeGreaterThan(0);
    // 20:04:30Z is 02:04:30 the next day in BST
    expect(screen.getByText("2026-12-03 02:04:30 BST")).toBeTruthy();
  });

  it("passes a filter to the API", async () => {
    const fetchFake = vi.fn(async (url: string) =>
      url.includes("/runs") ? json(runs) : json(incidents),
    );
    renderList(fetchFake);
    await screen.findByRole("link", { name: "INC-0007" });
    fireEvent.change(screen.getByLabelText("Severity"), {
      target: { value: "SEV-2" },
    });
    await waitFor(() =>
      expect(
        fetchFake.mock.calls.some(([u]) =>
          String(u).endsWith("/incidents?severity=SEV-2"),
        ),
      ).toBe(true),
    );
  });

  it("explains an empty list", async () => {
    renderList(
      vi.fn(async (url: string) =>
        url.includes("/runs") ? json(runs) : json([]),
      ),
    );
    expect(await screen.findByText(/No incidents match/)).toBeTruthy();
  });

  it("shows the API error message", async () => {
    renderList(
      vi.fn(async (url: string) =>
        url.includes("/runs")
          ? json(runs)
          : json(
              { error: "READ_ONLY_MODE", message: "store down", detail: "" },
              503,
            ),
      ),
    );
    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      "Could not load incidents: store down",
    );
  });
});
