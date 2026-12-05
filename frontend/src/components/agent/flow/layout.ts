/**
 * Pure view model for the agent flow graph: fixed positions (parent → child, top to bottom in two
 * phases), which handle each edge uses, and what the path so far says about every node and move.
 * No React here, so it is easy to test.
 */
import {
  situationText,
  type AgentGraph,
  type FlowEdge,
  type MoveBy,
  type PathStep,
} from "@/api/agentGraph";

export const COL_W = 290;
export const ROW_H = 170; // room for the output line and the arrow labels between boxes

/** [column, row]: column 0 = find the cause, 1 = fix it, 2 = humans and endings. */
export const GRID: Record<string, [number, number]> = {
  start: [0, 0],
  triage: [0, 1],
  investigator: [0, 2],
  attribution: [0, 3],
  impact: [0, 4],
  supervisor: [1, 0],
  planner: [1, 1],
  executor: [1, 2],
  verifier: [1, 3],
  learner: [1, 4],
  done: [1, 5],
  waiting_human: [2, 1.5],
  escalate: [2, 3],
  stop: [2, 4.5],
};

export function position(id: string): { x: number; y: number } {
  const [c, r] = GRID[id] ?? [2, 6];
  return { x: c * COL_W, y: r * ROW_H };
}

export const BY_COLOR: Record<MoveBy, string> = {
  agent: "#4f46e5", // indigo: the agent decided
  human: "#d97706", // amber: a person decided
  worker: "#0d9488", // teal: the background worker (verifier loop, timeouts)
};
export const BACKWARD_COLOR = "#e11d48"; // rose: going back to an earlier step
export const REFUSED_COLOR = "#dc2626"; // red: an AI suggestion the code refused
export const ALLOWED_COLOR = "#cbd5e1"; // light grey: allowed but not taken

/** Which side of the two boxes an edge leaves and enters, so arrows read top-down and back-arrows curve left. */
export function handles(
  from: string,
  to: string,
  backward: boolean,
): { sourceHandle: string; targetHandle: string } {
  const [fc, fr] = GRID[from] ?? [2, 6];
  const [tc, tr] = GRID[to] ?? [2, 6];
  if (backward) return { sourceHandle: "l-s", targetHandle: "l-t" };
  if (fc === tc && tr - fr > 1)
    return { sourceHandle: "l-s", targetHandle: "l-t" }; // skips boxes: go round them
  if (fc === tc && tr > fr) return { sourceHandle: "b", targetHandle: "t" };
  if (fc === tc) return { sourceHandle: "l-s", targetHandle: "l-t" };
  if (tc > fc) return { sourceHandle: "r-s", targetHandle: "l-t" };
  return { sourceHandle: "l-s", targetHandle: "r-t" };
}

export type NodeState = {
  visits: number;
  loops: number; // the same node again ("look again")
  current: boolean;
  steps: number[];
};

export type TakenEdge = {
  from: string;
  to: string;
  steps: number[];
  by: MoveBy;
  backward: boolean;
  last: PathStep;
};

export type RefusedEdge = {
  from: string;
  to: string;
  step: number;
  reason: string;
};

export type FlowView = {
  shown: PathStep[];
  nodes: Record<string, NodeState>;
  taken: TakenEdge[];
  refused: RefusedEdge[];
  allowed: FlowEdge[];
  current: string | null;
};

/** What the first `upto` moves of the path say (all of them when `upto` is null). */
export function flowView(g: AgentGraph, upto: number | null): FlowView {
  const shown = upto === null ? g.path : g.path.slice(0, upto);
  const ids = new Set(g.nodes.map((n) => n.id));
  const nodes: Record<string, NodeState> = {};
  for (const n of g.nodes)
    nodes[n.id] = { visits: 0, loops: 0, current: false, steps: [] };
  if (shown.length > 0) nodes.start.visits = 1;

  const taken = new Map<string, TakenEdge>();
  const refused: RefusedEdge[] = [];
  for (const p of shown) {
    const target = nodes[p.to];
    if (target) {
      target.visits += 1;
      target.steps.push(p.step);
      if (p.from === p.to && p.direction === "loop") target.loops += 1;
    }
    if (!p.allowed && p.suggested && ids.has(p.suggested))
      refused.push({
        from: p.from,
        to: p.suggested,
        step: p.step,
        reason: p.reason,
      });
    if (p.from === p.to) continue; // drawn as a ↺ badge on the box, not an arrow
    const key = `${p.from}→${p.to}`;
    const e = taken.get(key);
    if (e) {
      e.steps.push(p.step);
      e.backward ||= p.backward;
      e.last = p;
      e.by = p.by;
    } else {
      taken.set(key, {
        from: p.from,
        to: p.to,
        steps: [p.step],
        by: p.by,
        backward: p.backward,
        last: p,
      });
    }
  }
  const current = shown.length > 0 ? shown[shown.length - 1].to : null;
  if (current && nodes[current]) nodes[current].current = true;
  const allowed = g.edges.filter(
    (e) => e.from !== e.to && !taken.has(`${e.from}→${e.to}`),
  );
  return {
    shown,
    nodes,
    taken: [...taken.values()],
    refused,
    allowed,
    current,
  };
}

/** One plain sentence for where the agent is now (shown above the graph). */
export function headline(
  g: AgentGraph,
  current: string | null,
  live: boolean,
): string {
  const label = g.nodes.find((n) => n.id === current)?.label ?? current;
  if (!g.path.length)
    return "The agent has not worked on this incident yet. Press “Run the agent” to start it.";
  if (!g.runs.length)
    return `The background worker got as far as: ${label}. The agent has not run yet; press “Run the agent” to continue.`;
  if (live && g.running) return `The agent is working now: ${label}.`;
  if (current === "waiting_human")
    return `Waiting for a person. ${g.human_ask ?? "A human decision is needed."}`;
  if (current === "done")
    return "Finished: users recovered or nothing needed doing.";
  if (current === "escalate")
    return "Handed over to a human: the agent will not act on its own here.";
  if (current === "stop") {
    const last = g.path[g.path.length - 1];
    return `Stopped: ${last?.reason ?? "the run ended early"}.`;
  }
  return `Last step: ${label}.`;
}

/** What one step produced, in one line: the agent's tool results, or what the worker / a person did. */
export function stepOutput(p: PathStep): string {
  const results = p.did.map((d) => d.result).filter(Boolean);
  if (results.length) {
    if (p.to === "investigator") return results.join(" · ");
    return results[results.length - 1];
  }
  if (p.by !== "agent") return p.reason;
  if (p.to === "waiting_human") return `Paused: ${situationText(p.situation)}`;
  if (p.to === "done") return "Finished";
  if (p.to === "escalate") return "Handed to a human";
  if (p.to === "stop") return `Stopped: ${p.reason}`;
  return situationText(p.situation);
}

/** The latest output of every box, from the moves shown so far. */
export function nodeOutputs(shown: PathStep[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const p of shown) out[p.to] = stepOutput(p);
  return out;
}
