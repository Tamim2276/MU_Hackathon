import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Attribution, IncidentDetail } from "@/api/types";
import { LiveTopBar } from "@/components/LiveTopBar";
import { RoleProvider } from "@/components/RoleProvider";
import { ToastProvider } from "@/components/Toast";
import { ROLE_STORAGE_KEY } from "@/lib/roles";
import attributionMock from "@/mocks/evidence-incident.json";
import incidentMock from "@/mocks/incident.json";

import { HandOver, handOverFor } from "./HandOver";
import { PlanTab } from "./PlanTab";

const incident = incidentMock as IncidentDetail;
const attribution = attributionMock as Attribution;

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

const postBody = (fake: ReturnType<typeof vi.fn>, suffix: string) => {
  const call = fake.mock.calls.find(
    ([u, i]) =>
      String(u).endsWith(suffix) && (i as RequestInit)?.method === "POST",
  );
  return call ? JSON.parse(String((call[1] as RequestInit).body)) : undefined;
};

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("handOverFor", () => {
  it("picks the move the lifecycle allows", () => {
    expect(handOverFor("ESCALATED")?.verb).toBe("resume");
    expect(handOverFor("RESOLVED")?.verb).toBe("reopen");
    expect(handOverFor("AWAITING_APPROVAL")?.verb).toBe("escalate");
    expect(handOverFor("VERIFYING")?.verb).toBe("escalate");
    expect(handOverFor("NEEDS_REVIEW")).toBeNull();
  });
});

describe("HandOver", () => {
  it("resumes an escalated incident with a reason", async () => {
    const fake = vi.fn(async () => json(incident));
    wrap(<HandOver incident={{ ...incident, status: "ESCALATED" }} />, fake);
    fireEvent.change(screen.getByLabelText("Hand-over reason"), {
      target: { value: "owner fixed the controller" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Resume (back to planning)" }),
    );
    await waitFor(() =>
      expect(postBody(fake, "/resume")).toEqual({
        reason: "owner fixed the controller",
      }),
    );
  });

  it("needs a reason and the right role", async () => {
    wrap(<HandOver incident={incident} />, vi.fn(), "service_owner");
    expect(
      (
        screen.getByRole("button", {
          name: "Escalate to a human owner",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
  });
});

describe("Propose plan from the cause", () => {
  it("posts only the remediation path when the attribution carries a plan_request", async () => {
    const withRequest: Attribution = {
      ...attribution,
      plan_request: {
        mechanism: "pool_limit_lowered",
        target: "DestinationRule/ledger-service",
      },
    };
    const fake = vi.fn(async (u: string, i?: RequestInit) => {
      if (i?.method === "POST") return json({}, 201);
      if (u.includes("/evidence?incident_id=")) return json(withRequest);
      return json([]);
    });
    wrap(<PlanTab incident={{ ...incident, status: "ATTRIBUTED" }} />, fake);
    expect(
      await screen.findByRole("button", {
        name: "Propose plan from the cause",
      }),
    ).toBeTruthy();
    fireEvent.click(
      screen.getByRole("button", { name: "Propose plan from the cause" }),
    );
    await waitFor(() =>
      expect(postBody(fake, "/plans")).toEqual({
        remediation_adapter: "simulated_cluster",
      }),
    );
  });
});

describe("LiveTopBar", () => {
  it("names the instance and version from /system/status", async () => {
    wrap(
      <LiveTopBar />,
      vi.fn(async () => json({ instance_id: "api1", app_version: "1.0.0" })),
    );
    expect(await screen.findByText("instance api1 · v1.0.0")).toBeTruthy();
  });
});
