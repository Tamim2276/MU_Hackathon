import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AgentGraph } from "@/api/agentGraph";
import { RoleProvider } from "@/components/RoleProvider";
import graphMock from "@/mocks/agent-graph.json";

import { AgentFlowGraph, toReactFlow } from "./AgentFlowGraph";
import { flowView, handles, headline } from "./layout";

const graph = graphMock as unknown as AgentGraph;

// React Flow measures the DOM; jsdom has no layout, so give it the few APIs it asks for.
beforeEach(() => {
  class RO {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal(
    "DOMMatrixReadOnly",
    class {
      m22 = 1;
      constructor() {}
    },
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderGraph(fetcher: ReturnType<typeof vi.fn>) {
  vi.stubGlobal("fetch", fetcher);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <RoleProvider>
      <QueryClientProvider client={client}>
        <AgentFlowGraph incidentId="INC-0001" />
      </QueryClientProvider>
    </RoleProvider>,
  );
}

describe("flow view (pure)", () => {
  it("marks the backward re-plan, the refused suggestion and where the agent is now", () => {
    const v = flowView(graph, null);
    const back = v.taken.find((t) => t.backward);
    expect(back).toMatchObject({
      from: "verifier",
      to: "planner",
      by: "worker",
    });
    expect(v.refused).toEqual([
      expect.objectContaining({ from: "triage", to: "executor", step: 2 }),
    ]);
    expect(v.current).toBe("waiting_human");
    expect(v.nodes.planner.steps).toEqual([5, 10]);
    expect(v.nodes.learner.visits).toBe(0);
    // allowed moves that were taken are not drawn twice
    expect(
      v.allowed.some((e) => e.from === "triage" && e.to === "investigator"),
    ).toBe(false);
  });

  it("replay shows only the first n moves", () => {
    const v = flowView(graph, 3);
    expect(v.shown.map((p) => p.to)).toEqual([
      "triage",
      "investigator",
      "attribution",
    ]);
    expect(v.current).toBe("attribution");
    expect(v.nodes.planner.visits).toBe(0);
  });

  it("back arrows curve on the left; same-column moves go top to bottom", () => {
    expect(handles("verifier", "planner", true)).toEqual({
      sourceHandle: "l-s",
      targetHandle: "l-t",
    });
    expect(handles("triage", "investigator", false)).toEqual({
      sourceHandle: "b",
      targetHandle: "t",
    });
    expect(handles("planner", "waiting_human", false).sourceHandle).toBe("r-s");
  });

  it("says in plain words what the human should do", () => {
    expect(headline(graph, "waiting_human", true)).toBe(
      `Waiting for a person. ${graph.human_ask}`,
    );
    const empty = { ...graph, path: [], runs: [] };
    expect(headline(empty, null, true)).toMatch(
      /has not worked on this incident yet/,
    );
  });

  it("builds one arrow per move plus the refused suggestion; allowed moves only when asked", () => {
    const off = toReactFlow(graph, null, null, false, true);
    expect(off.edges.filter((e) => e.id.startsWith("allowed:"))).toHaveLength(
      0,
    );
    expect(off.edges.some((e) => e.id.startsWith("refused:"))).toBe(true);
    const back = off.edges.find((e) => e.id === "taken:verifier→planner");
    expect(String(back?.label)).toMatch(/^↩ 10/);
    const on = toReactFlow(graph, null, null, true, true);
    expect(
      on.edges.filter((e) => e.id.startsWith("allowed:")).length,
    ).toBeGreaterThan(0);
  });
});

describe("AgentFlowGraph", () => {
  it("loads the graph for the incident, shows the headline and every agent box", async () => {
    const fetcher = vi.fn(
      async (url: string | URL | Request) => (void url, json(graph)),
    );
    renderGraph(fetcher);
    expect(
      await screen.findByText(`Waiting for a person. ${graph.human_ask}`),
    ).toBeTruthy();
    expect(String(fetcher.mock.calls[0][0])).toContain(
      "/agent/graph?incident_id=INC-0001",
    );
    for (const id of [
      "triage",
      "investigator",
      "planner",
      "verifier",
      "waiting_human",
    ])
      expect(screen.getByTestId(`flow-node-${id}`)).toBeTruthy();
    expect(screen.getByTestId("flow-node-waiting_human").dataset.current).toBe(
      "yes",
    );
    expect(screen.getByTestId("flow-node-learner").dataset.visited).toBe("no");
  });

  it("clicking a box explains what it did, including the refused AI suggestion", async () => {
    renderGraph(vi.fn(async () => json(graph)));
    fireEvent.click(await screen.findByTestId("flow-node-investigator"));
    const panel = await screen.findByRole("complementary", {
      name: "What Investigator did",
    });
    expect(within(panel).getByText(/The AI suggested “Executor”/)).toBeTruthy();
    expect(
      within(panel).getAllByText(/query_logs|get_trace/).length,
    ).toBeGreaterThan(0);
    fireEvent.click(
      within(panel).getByRole("button", { name: "Close details" }),
    );
    expect(
      screen.queryByRole("complementary", { name: "What Investigator did" }),
    ).toBeNull();
  });

  it("replays the path step by step", async () => {
    renderGraph(vi.fn(async () => json(graph)));
    await screen.findByText(
      `Step ${graph.path.length} of ${graph.path.length}`,
    );
    fireEvent.click(screen.getByRole("button", { name: "Previous step" }));
    expect(
      screen.getByText(new RegExp(`^Step ${graph.path.length - 1} of`)),
    ).toBeTruthy();
    vi.useFakeTimers();
    fireEvent.click(screen.getByRole("button", { name: /Continue/ }));
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });
    vi.useRealTimers();
    await waitFor(() =>
      expect(
        screen.getByText(`Step ${graph.path.length} of ${graph.path.length}`),
      ).toBeTruthy(),
    );
  });

  it("runs the agent with the acting role and shows a refusal in plain words", async () => {
    const fetcher = vi.fn(
      async (url: string | URL | Request, init?: RequestInit) => {
        if (String(url).endsWith("/agent/run") && init?.method === "POST")
          return json(
            {
              error: "INVALID_TRANSITION",
              message: "taken over by demo-sre",
              detail: "",
            },
            409,
          );
        return json(graph);
      },
    );
    renderGraph(fetcher);
    fireEvent.click(
      await screen.findByRole("button", { name: "Run the agent" }),
    );
    expect((await screen.findByRole("alert")).textContent).toMatch(
      /taken over/,
    );
    const post = fetcher.mock.calls.find(([u]) =>
      String(u).endsWith("/agent/run"),
    );
    expect(new Headers(post?.[1]?.headers).get("X-Role")).toBeTruthy();
  });
});

describe("every agent's output", () => {
  it("each box shows what it produced and the list shows every step", async () => {
    const { stepOutput } = await import("./layout");
    const attribution = graph.path.find((p) => p.to === "attribution")!;
    expect(stepOutput(attribution)).toMatch(/^cause: .+→/);
    const investigator = graph.path.find((p) => p.to === "investigator")!;
    expect(stepOutput(investigator)).toMatch(/metric samples/);
    renderGraph(
      vi.fn(async (url: string | URL | Request) => (void url, json(graph))),
    );
    const out = await screen.findByTestId("flow-output-attribution");
    expect(out.textContent).toMatch(/^cause: /);
    const list = screen.getByRole("region", { name: "Every step's output" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(
      graph.path.length,
    );
  });
});
