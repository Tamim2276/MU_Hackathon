import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Attribution, IncidentDetail, Plan } from "@/api/types";
import { RoleProvider } from "@/components/RoleProvider";
import { ToastProvider } from "@/components/Toast";
import { planCreateFrom, suggestMechanism } from "@/lib/plans";
import { ROLE_STORAGE_KEY } from "@/lib/roles";
import attributionMock from "@/mocks/evidence-incident.json";
import incidentMock from "@/mocks/incident.json";
import plansMock from "@/mocks/plans.json";

import { PlanTab, executeResultText, latestPlan } from "./PlanTab";

const incident = incidentMock as IncidentDetail;
const plans = plansMock as Plan[];
const attribution = attributionMock as Attribution;
const approvedPlan: Plan = { ...plans[0], status: "approved" };

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

type Fake = ReturnType<typeof vi.fn>;

function renderTab(
  fetchFake: Fake,
  role = "sre_oncall",
  inc: IncidentDetail = incident,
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
          <PlanTab incident={inc} />
        </ToastProvider>
      </QueryClientProvider>
    </RoleProvider>,
  );
}

function posts(fake: Fake, suffix: string) {
  return fake.mock.calls.filter(
    ([u, i]) =>
      String(u).endsWith(suffix) && (i as RequestInit)?.method === "POST",
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("plan helpers", () => {
  it("suggests a mechanism from the changed fields, never from ids", () => {
    expect(suggestMechanism(attribution)).toBe("pool_limit_lowered");
    expect(
      suggestMechanism({
        ...attribution,
        changes: [
          { field: "http[0].retries.attempts", previous: "0", current: "2" },
        ],
      }),
    ).toBe("retries_amplified");
    expect(suggestMechanism({ ...attribution, cause_kind: "pod" })).toBe(
      "pod_crash_loop",
    );
    expect(suggestMechanism({ ...attribution, decision: "UNATTRIBUTED" })).toBe(
      "insufficient_evidence",
    );
  });
  it("builds the plan body from the attribution", () => {
    const body = planCreateFrom(
      attribution,
      "pool_limit_lowered",
      "simulated_cluster",
    );
    expect(body.target).toBe("DestinationRule/ledger-service");
    expect(body.target_service).toBe("ledger-service");
    expect(body.changes).toHaveLength(2);
  });
  it("picks the newest plan version", () => {
    expect(
      latestPlan([plans[0], { ...plans[0], id: "PLAN-0005", version: 2 }])?.id,
    ).toBe("PLAN-0005");
  });
  it("words 202 and 200 differently", () => {
    expect(executeResultText(202, "EXE-1")).toMatch(/^Queued EXE-1/);
    expect(executeResultText(200, "EXE-1")).toMatch(
      /Replay recorded — same key, no second effect/,
    );
  });
});

describe("PlanTab", () => {
  it("shows the whole safety chain with the holding guard and its reason", async () => {
    renderTab(
      vi.fn(async (u: string) =>
        u.endsWith("/plans") ? json(plans) : json([]),
      ),
    );
    const chain = await screen.findByRole("table", {
      name: "Safety chain for ACT-0009",
    });
    expect(within(chain).getAllByRole("row")).toHaveLength(10); // header + 9 guards
    const recency = within(chain).getByText("human_recency").closest("tr")!;
    expect(within(recency).getByText("hold")).toBeTruthy();
    expect(within(recency).getByText(/changed it 10 min ago/)).toBeTruthy();
    expect(screen.getByText("held — needs a named human")).toBeTruthy();
  });

  it("approve is disabled for service_owner (ET-100)", async () => {
    renderTab(
      vi.fn(async (u: string) =>
        u.endsWith("/plans") ? json(plans) : json([]),
      ),
      "service_owner",
    );
    const approve = await screen.findByRole("button", { name: "Approve" });
    expect((approve as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getAllByText(/Needs approve_action/).length).toBeGreaterThan(
      0,
    );
  });

  it("approves the exact action with its arguments hash", async () => {
    const fake = vi.fn(async (u: string, i?: RequestInit) =>
      i?.method === "POST"
        ? json(approvedPlan)
        : u.endsWith("/plans")
          ? json(plans)
          : json([]),
    );
    renderTab(fake, "platform_engineer");
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    await waitFor(() => expect(posts(fake, "/approvals")).toHaveLength(1));
    expect(
      JSON.parse(String((posts(fake, "/approvals")[0][1] as RequestInit).body)),
    ).toEqual({
      plan_id: "PLAN-0004",
      action_id: "ACT-0009",
      decision: "approved",
      args_hash: "sha256:3be1c0",
      rationale: "",
    });
  });

  it("reject needs a rationale", async () => {
    renderTab(
      vi.fn(async (u: string) =>
        u.endsWith("/plans") ? json(plans) : json([]),
      ),
    );
    fireEvent.click(await screen.findByRole("button", { name: "Reject" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/Say why/);
  });

  it("execute sends an Idempotency-Key; send again reuses it and shows the replay (ET-100)", async () => {
    let n = 0;
    const fake = vi.fn(async (u: string, i?: RequestInit) => {
      if (i?.method === "POST" && u.endsWith("/actions")) {
        n += 1;
        const key = (i.headers as Record<string, string>)["Idempotency-Key"];
        return json(
          {
            execution_id: "EXE-0001",
            action_id: "ACT-0009",
            status: "queued",
            idempotency_key: key,
          },
          n === 1 ? 202 : 200,
        );
      }
      return u.endsWith("/plans") ? json([approvedPlan]) : json([]);
    });
    renderTab(fake, "sre_oncall", { ...incident, status: "EXECUTING" });
    fireEvent.click(await screen.findByRole("button", { name: "Execute" }));
    expect((await screen.findByRole("status")).textContent).toMatch(
      /Queued EXE-0001/,
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Send again (same key)" }),
    );
    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toMatch(/Replay recorded/),
    );
    const keys = posts(fake, "/actions").map(
      ([, i]) =>
        ((i as RequestInit).headers as Record<string, string>)[
          "Idempotency-Key"
        ],
    );
    expect(keys).toHaveLength(2);
    expect(keys[0]).toMatch(/^ui-/);
    expect(keys[1]).toBe(keys[0]);
  });

  it("offers to propose a plan when the cause is attributed and none exists", async () => {
    const fake = vi.fn(async (u: string, i?: RequestInit) => {
      if (i?.method === "POST") return json(plans[0], 201);
      if (u.includes("/evidence?incident_id=")) return json(attribution);
      return json([]);
    });
    renderTab(fake, "sre_oncall", { ...incident, status: "ATTRIBUTED" });
    expect(
      ((await screen.findByLabelText("Mechanism")) as HTMLSelectElement).value,
    ).toBe("pool_limit_lowered");
    fireEvent.click(screen.getByRole("button", { name: "Propose plan" }));
    await waitFor(() => expect(posts(fake, "/plans")).toHaveLength(1));
    const body = JSON.parse(
      String((posts(fake, "/plans")[0][1] as RequestInit).body),
    );
    expect(body.mechanism).toBe("pool_limit_lowered");
    expect(body.remediation_adapter).toBe("simulated_cluster");
  });

  it("explains a refused plan (G / H)", async () => {
    const refused: Plan = {
      ...plans[0],
      status: "refused",
      actions: [
        {
          ...plans[0].actions[0],
          decision: "refuse",
          verdicts: [
            {
              guard: "self_heal_owner",
              outcome: "refuse",
              reason: "argocd self-heal reverts within 30 s",
            },
          ],
        },
      ],
    };
    renderTab(
      vi.fn(async (u: string) =>
        u.endsWith("/plans") ? json([refused]) : json([]),
      ),
    );
    expect(
      (await screen.findByText(/A guard refused the first action/)).textContent,
    ).toMatch(/escalated/);
    expect(
      screen.getByText("argocd self-heal reverts within 30 s"),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Execute" })).toBeNull();
  });
});
