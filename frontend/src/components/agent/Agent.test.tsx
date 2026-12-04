import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Autonomy, Trajectory } from "@/api/agent";
import type { IncidentDetail } from "@/api/types";
import { AgentTab } from "@/components/incidents/AgentTab";
import { LearnView } from "@/components/learn/LearnView";
import { RoleProvider } from "@/components/RoleProvider";
import { ToastProvider } from "@/components/Toast";
import { ROLE_STORAGE_KEY } from "@/lib/roles";
import autonomyMock from "@/mocks/agent-autonomy.json";
import trajectoryMock from "@/mocks/agent-trajectory.json";
import calibrationMock from "@/mocks/calibration.json";
import correctionsMock from "@/mocks/corrections.json";
import incidentMock from "@/mocks/incident.json";

import { AgentControls, autonomyPayload } from "./AgentControls";
import { TrajectoryPlayer } from "./TrajectoryPlayer";

const trajectory = trajectoryMock as unknown as Trajectory;
const autonomy = autonomyMock as Autonomy;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function wrap(
  node: React.ReactNode,
  fake: ReturnType<typeof vi.fn>,
  role = "sre_oncall",
) {
  window.localStorage.setItem(ROLE_STORAGE_KEY, role);
  vi.stubGlobal("fetch", fake);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <RoleProvider>
      <QueryClientProvider client={client}>
        <ToastProvider autoDismissMs={0}>{node}</ToastProvider>
      </QueryClientProvider>
    </RoleProvider>,
  );
}

const postBody = (
  fake: ReturnType<typeof vi.fn>,
  suffix: string,
  method = "POST",
) => {
  const call = fake.mock.calls.find(
    ([u, i]) =>
      String(u).endsWith(suffix) && (i as RequestInit)?.method === method,
  );
  return call ? JSON.parse(String((call[1] as RequestInit).body)) : undefined;
};

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("TrajectoryPlayer", () => {
  it("steps through the trajectory showing agent, tool, model and guardrails per layer", () => {
    wrap(
      <TrajectoryPlayer trajectory={trajectory} evidenceRunId="RUN-0001" />,
      vi.fn(),
    );
    expect(screen.getByText("1 / 5")).toBeTruthy();
    expect(screen.getByText("agent: supervisor")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText("3 / 5")).toBeTruthy();
    expect(screen.getByText("agent: investigator")).toBeTruthy();
    expect(screen.getByText("tool query_logs")).toBeTruthy();
    expect(screen.getByText("gemini-3.8-live")).toBeTruthy();
    expect(
      screen.getByRole("link", { name: "LOG-A1" }).getAttribute("href"),
    ).toBe("/evidence/RUN-0001/LOG-A1");
    const guards = screen.getByRole("table", { name: "Guardrails at step 3" });
    expect(within(guards).getByText("allowlist")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Last" }));
    expect(screen.getByText("5 / 5")).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: "Next" }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
  });

  it("shows supervisor decisions: suggested → chosen, rejected ones marked", () => {
    wrap(<TrajectoryPlayer trajectory={trajectory} />, vi.fn());
    const list = screen.getByRole("region", { name: "Supervisor decisions" });
    const rejected = within(list).getByText("rejected").closest("li")!;
    expect(rejected.className).toContain("bg-red-50");
    expect(rejected.textContent).toMatch(/suggested executor → chosen impact/);
  });

  it("shows the budget against its limits", () => {
    wrap(<TrajectoryPlayer trajectory={trajectory} />, vi.fn());
    expect(screen.getByText("7 of 12")).toBeTruthy();
    expect(screen.getByText("41 s of 300 s")).toBeTruthy();
  });
});

describe("AgentTab", () => {
  it("says plainly when the agent API is not on the server yet", async () => {
    wrap(
      <AgentTab incident={incidentMock as IncidentDetail} />,
      vi.fn(async () =>
        json({ error: "NOT_FOUND", message: "Not Found", detail: "" }, 404),
      ),
    );
    expect(
      await screen.findByText(/agent API is not on this server yet/),
    ).toBeTruthy();
  });
});

describe("Kill switch and autonomy", () => {
  const api = () =>
    vi.fn(async (u: string, i?: RequestInit) => {
      if (i?.method && i.method !== "GET") return json({});
      if (u.endsWith("/agent/autonomy")) return json(autonomy);
      return json([]);
    });

  it("kill switch needs a confirm and a reason, then posts {on, reason}", async () => {
    const fake = api();
    wrap(<AgentControls />, fake);
    fireEvent.click(
      await screen.findByRole("button", { name: "Turn the kill switch on…" }),
    );
    const confirm = screen.getByRole("button", {
      name: "Yes, stop every agent",
    }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Kill switch reason"), {
      target: { value: "agent looping on G" },
    });
    fireEvent.click(confirm);
    await waitFor(() =>
      expect(postBody(fake, "/agent/kill-switch")).toEqual({
        on: true,
        reason: "agent looping on G",
      }),
    );
  });

  it("kill switch is disabled for service_owner", async () => {
    wrap(<AgentControls />, api(), "service_owner");
    expect(
      (
        (await screen.findByRole("button", {
          name: "Turn the kill switch on…",
        })) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
  });

  it("autonomy edit sends the whole table with the changed level and a reason", async () => {
    const fake = api();
    wrap(<AgentControls />, fake);
    fireEvent.change(await screen.findByLabelText("Autonomy for set_field"), {
      target: { value: "L3" },
    });
    fireEvent.change(screen.getByLabelText("Autonomy reason"), {
      target: { value: "demo: execute at L3" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save 1 change" }));
    await waitFor(() =>
      expect(postBody(fake, "/agent/autonomy", "PUT")).toBeDefined(),
    );
    const body = postBody(fake, "/agent/autonomy", "PUT");
    expect(body.per_action.set_field).toBe("L3");
    expect(body.per_action.open_revert_pr).toBe("L1");
    expect(body).toMatchObject({
      default: "L1",
      reason: "demo: execute at L3",
    });
    expect(autonomyPayload(autonomy, {}, "L0", " x ").default).toBe("L0");
  });
});

describe("LearnView", () => {
  it("shows calibration and corrections with where they were reused", async () => {
    wrap(
      <LearnView />,
      vi.fn(async (u: string) =>
        u.endsWith("/calibration")
          ? json(calibrationMock)
          : u.endsWith("/corrections")
            ? json(correctionsMock)
            : json([]),
      ),
    );
    expect(await screen.findByText("83%")).toBeTruthy();
    expect(screen.getByText("97.7%")).toBeTruthy();
    expect(await screen.findByText("COR-0001")).toBeTruthy();
    expect(screen.getByRole("link", { name: "INC-0012" })).toBeTruthy();
  });

  it("says when calibration is not served yet", async () => {
    wrap(
      <LearnView />,
      vi.fn(async () =>
        json({ error: "NOT_FOUND", message: "Not Found", detail: "" }, 404),
      ),
    );
    expect(
      await screen.findByText(/calibration is not on this API yet/),
    ).toBeTruthy();
  });
});
