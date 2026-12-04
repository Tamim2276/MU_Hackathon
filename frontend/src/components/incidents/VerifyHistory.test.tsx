import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { apiFetch } from "@/api/client";
import type { Execution, HistoryEntry, IncidentDetail } from "@/api/types";
import { EvidenceView } from "@/components/evidence/EvidenceViewer";
import { LiveBanners } from "@/components/LiveBanners";
import { RoleProvider } from "@/components/RoleProvider";
import { ToastProvider } from "@/components/Toast";
import { clearReadOnly, isReadOnly } from "@/lib/readOnly";
import { ROLE_STORAGE_KEY } from "@/lib/roles";
import { changeText, closeBlockedReason, verifyState } from "@/lib/verify";
import changeMock from "@/mocks/evidence-item.json";
import executionsMock from "@/mocks/executions.json";
import incidentMock from "@/mocks/incident.json";

import { HistoryTab } from "./HistoryTab";
import { VerifyCloseTab } from "./VerifyCloseTab";

const incident = incidentMock as IncidentDetail;
const executions = executionsMock as Execution[];

function ev(
  seq: number,
  event_type: string,
  extra: Partial<HistoryEntry> = {},
): HistoryEntry {
  return {
    id: 100 + seq,
    stream_id: "INC-0007",
    seq,
    event_type,
    at: `2026-12-02T20:0${Math.min(seq, 9)}:00Z`,
    actor: "verifier",
    role: "system",
    note: null,
    before: null,
    after: null,
    ...extra,
  };
}

const verifiedHistory = [
  ev(1, "incident_detected"),
  ev(2, "approval_granted", {
    actor: "demo-platform_engineer",
    role: "platform_engineer",
  }),
  ev(3, "action_dispatched"),
  ev(4, "action_executed"),
  ev(5, "recovery_verified", { note: "3 ticks under objective" }),
];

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

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
  clearReadOnly();
});

describe("verifyState", () => {
  it("counts a recovery only for the current attempt", () => {
    expect(verifyState(verifiedHistory, executions).verified?.seq).toBe(5);
    const retried = [
      ...verifiedHistory,
      ev(6, "verification_failed", { note: "symptom persists" }),
    ];
    const s = verifyState(retried, executions);
    expect(s.verified).toBeUndefined();
    expect(s.failed?.note).toBe("symptom persists");
    expect(s.applied?.id).toBe("EXE-0003");
  });
  it("explains why Close is disabled", () => {
    const none = verifyState([], []);
    expect(closeBlockedReason("EXECUTING", none)).toMatch(
      /only while VERIFYING/,
    );
    expect(closeBlockedReason("VERIFYING", none)).toMatch(/Not verified yet/);
    expect(
      closeBlockedReason("VERIFYING", verifyState(verifiedHistory, [])),
    ).toBeNull();
  });
  it("prints before/after compactly", () => {
    expect(changeText({ status: "VERIFYING" }, { status: "RESOLVED" })).toBe(
      "status: VERIFYING → status: RESOLVED",
    );
    expect(changeText(null, null)).toBe("");
  });
});

describe("VerifyCloseTab", () => {
  const api = (history: HistoryEntry[]) =>
    vi.fn(async (u: string, i?: RequestInit) => {
      if (i?.method === "POST")
        return json(
          {
            error: "VERIFICATION_MISSING",
            message: "INC-0007 has no recorded recovery verification",
            detail: "wait for the verifier",
          },
          409,
        );
      if (u.includes("/executions")) return json(executions);
      return json(history);
    });

  it("Close is disabled before verification; a forced call shows the 409 (ET-100)", async () => {
    const fake = api(verifiedHistory.slice(0, 4));
    wrap(
      <VerifyCloseTab incident={{ ...incident, status: "VERIFYING" }} />,
      fake,
    );
    const closeBtn = await screen.findByRole("button", {
      name: "Close incident",
    });
    expect((closeBtn as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getAllByText(/Not verified yet/).length).toBeGreaterThan(0);
    fireEvent.click(
      screen.getByRole("button", {
        name: "Try to close anyway (shows the refusal)",
      }),
    );
    expect(
      await screen.findByText(/no recorded recovery verification/),
    ).toBeTruthy();
  });

  it("Close is enabled once recovery is verified and posts the note", async () => {
    const fake = vi.fn(async (u: string, i?: RequestInit) =>
      i?.method === "POST"
        ? json({})
        : u.includes("/executions")
          ? json(executions)
          : json(verifiedHistory),
    );
    wrap(
      <VerifyCloseTab incident={{ ...incident, status: "VERIFYING" }} />,
      fake,
    );
    expect(await screen.findByText("verified")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Closing note"), {
      target: { value: "users recovered" },
    });
    const closeBtn = screen.getByRole("button", {
      name: "Close incident",
    }) as HTMLButtonElement;
    expect(closeBtn.disabled).toBe(false);
    fireEvent.click(closeBtn);
    await waitFor(() =>
      expect(
        fake.mock.calls.some(
          ([u, i]) =>
            String(u).endsWith("/closure") &&
            (i as RequestInit)?.method === "POST",
        ),
      ).toBe(true),
    );
    const [, init] = fake.mock.calls.find(([u]) =>
      String(u).endsWith("/closure"),
    )!;
    expect(JSON.parse(String((init as RequestInit).body))).toEqual({
      note: "users recovered",
    });
    expect(
      await screen.findByText(/Error budget used by this incident/),
    ).toBeTruthy();
  });

  it("Close is disabled for service_owner with the reason", async () => {
    wrap(
      <VerifyCloseTab incident={{ ...incident, status: "VERIFYING" }} />,
      api(verifiedHistory),
      "service_owner",
    );
    const closeBtn = await screen.findByRole("button", {
      name: "Close incident",
    });
    expect((closeBtn as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/Needs close_incident/)).toBeTruthy();
  });
});

describe("HistoryTab", () => {
  it("shows events in order with BST time and actor, and filters by type", async () => {
    wrap(
      <HistoryTab incidentId="INC-0007" />,
      vi.fn(async () => json([...verifiedHistory].reverse())),
    );
    const items = await screen.findAllByRole("listitem");
    expect(items[0].textContent).toContain("incident_detected");
    expect(items[0].textContent).toContain("2026-12-03 02:01:00 BST");
    expect(
      screen.getByText("demo-platform_engineer (platform_engineer)"),
    ).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Event type"), {
      target: { value: "recovery_verified" },
    });
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
  });
});

describe("READ-ONLY", () => {
  it("a 503 READ_ONLY_MODE turns the red banner on; a later write clears it (ET-100)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        json(
          {
            error: "READ_ONLY_MODE",
            message: "audit store unreachable",
            detail: "analysis only",
          },
          503,
        ),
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
    expect(screen.queryByRole("alert")).toBeNull();
    await act(async () => {
      await apiFetch("/incidents/INC-0007/actions", {
        role: "sre_oncall",
        method: "POST",
        body: {},
      }).catch(() => {});
    });
    expect(isReadOnly()).toBe(true);
    expect(screen.getByRole("alert").textContent).toMatch(/READ-ONLY/);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => json({ ok: true })),
    );
    await act(async () => {
      await apiFetch("/incidents/INC-0007/approvals", {
        role: "sre_oncall",
        method: "POST",
        body: {},
      });
    });
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("EvidenceView", () => {
  it("shows a change with its diff, untrusted message, query and who cites it", async () => {
    const fake = vi.fn(async (u: string) =>
      u.includes("/query?")
        ? json({
            count: 1,
            refs: ["CFG-014"],
            backend: "fixture-db",
            adapter_query: "x",
            gaps: [],
          })
        : json(changeMock),
    );
    wrap(<EvidenceView runId="RUN-0001" refId="CFG-014" />, fake);
    expect(
      await screen.findByRole("heading", { name: "CFG-014" }),
    ).toBeTruthy();
    expect(
      screen.getByText("hotfix: cap ledger upstream connections during freeze")
        .tagName,
    ).toBe("PRE");
    expect(
      screen.getByRole("link", { name: "INC-0007" }).getAttribute("href"),
    ).toBe("/incidents/INC-0007");
    fireEvent.click(screen.getByRole("button", { name: "Re-run query" }));
    expect((await screen.findByRole("status")).textContent).toMatch(
      /1 result\(s\) from fixture-db: CFG-014/,
    );
  });
});
