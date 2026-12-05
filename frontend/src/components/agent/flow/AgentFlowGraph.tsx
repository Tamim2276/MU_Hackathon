"use client";

import "@xyflow/react/dist/style.css";

import {
  Background,
  Controls,
  MarkerType,
  ReactFlow,
  type Edge,
  type NodeTypes,
} from "@xyflow/react";
import { useEffect, useMemo, useState } from "react";

import {
  situationText,
  useAgentGraph,
  useRunAgent,
  type AgentGraph,
} from "@/api/agentGraph";
import { describeError } from "@/components/Toast";

import { FlowNodeCard, type FlowRFNode } from "./FlowNodeCard";
import {
  ALLOWED_COLOR,
  BACKWARD_COLOR,
  BY_COLOR,
  REFUSED_COLOR,
  flowView,
  handles,
  headline,
  nodeOutputs,
  position,
  stepOutput,
} from "./layout";
import { NodePanel } from "./NodePanel";

const nodeTypes: NodeTypes = { flow: FlowNodeCard };
const REPLAY_MS = 900;

function arrow(color: string) {
  return { type: MarkerType.ArrowClosed, color, width: 18, height: 18 };
}

/** Build React Flow nodes and edges from the graph and the part of the path being shown. */
export function toReactFlow(
  graph: AgentGraph,
  upto: number | null,
  selected: string | null,
  showAllowed: boolean,
  live: boolean,
): { nodes: FlowRFNode[]; edges: Edge[]; view: ReturnType<typeof flowView> } {
  const view = flowView(graph, upto);
  const outputs = nodeOutputs(view.shown);
  const nodes: FlowRFNode[] = graph.nodes.map((n) => ({
    id: n.id,
    type: "flow",
    position: position(n.id),
    draggable: false,
    data: {
      node: n,
      state: view.nodes[n.id],
      output: outputs[n.id],
      selected: selected === n.id,
      live,
    },
  }));
  const edges: Edge[] = [];
  if (showAllowed)
    for (const e of view.allowed)
      edges.push({
        id: `allowed:${e.from}→${e.to}`,
        source: e.from,
        target: e.to,
        ...handles(e.from, e.to, e.direction === "backward"),
        style: {
          stroke: ALLOWED_COLOR,
          strokeWidth: 1.2,
          strokeDasharray: "4 4",
        },
        markerEnd: arrow(ALLOWED_COLOR),
        zIndex: 0,
      });
  for (const t of view.taken) {
    const color = t.backward ? BACKWARD_COLOR : BY_COLOR[t.by];
    const words = situationText(t.last.situation);
    edges.push({
      id: `taken:${t.from}→${t.to}`,
      source: t.from,
      target: t.to,
      ...handles(t.from, t.to, t.backward),
      animated: live && graph.running && t.last.step === view.shown.length,
      label: `${t.backward ? "↩ " : ""}${t.steps.join(", ")}`, // short: the words are in the hover and the list
      ariaLabel: words,
      labelStyle: { fontSize: 11, fontWeight: 600, fill: color },
      labelBgStyle: { fill: "#ffffff", fillOpacity: 0.9 },
      labelBgPadding: [4, 2],
      style: { stroke: color, strokeWidth: t.backward ? 3 : 2.4 },
      markerEnd: arrow(color),
      zIndex: 2,
    });
  }
  for (const r of view.refused)
    edges.push({
      id: `refused:${r.step}:${r.from}→${r.to}`,
      source: r.from,
      target: r.to,
      ...handles(r.from, r.to, false),
      label: `✗ ${r.step}`,
      labelStyle: { fontSize: 10, fontWeight: 600, fill: REFUSED_COLOR },
      labelBgStyle: { fill: "#fef2f2", fillOpacity: 0.95 },
      style: {
        stroke: REFUSED_COLOR,
        strokeWidth: 1.6,
        strokeDasharray: "6 4",
      },
      markerEnd: arrow(REFUSED_COLOR),
      zIndex: 1,
    });
  return { nodes, edges, view };
}

function Legend() {
  const item = (color: string, text: string, dashed = false) => (
    <span className="flex items-center gap-1.5">
      <svg width="28" height="8" aria-hidden>
        <line
          x1="0"
          y1="4"
          x2="28"
          y2="4"
          stroke={color}
          strokeWidth="3"
          strokeDasharray={dashed ? "5 4" : undefined}
        />
      </svg>
      {text}
    </span>
  );
  return (
    <div
      className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-700"
      aria-label="Legend"
    >
      {item(BY_COLOR.agent, "the agent moved")}
      {item(BY_COLOR.human, "a person decided")}
      {item(BY_COLOR.worker, "background worker")}
      {item(BACKWARD_COLOR, "went back (↩)")}
      {item(REFUSED_COLOR, "AI suggestion refused", true)}
      {item(ALLOWED_COLOR, "allowed, not taken", true)}
    </div>
  );
}

/** The agent's flow on one incident as a graph, live while it works, with step-by-step replay. */
export function AgentFlowGraph({ incidentId }: { incidentId: string | null }) {
  const graph = useAgentGraph(incidentId);
  const runAgent = useRunAgent(incidentId);
  const [selected, setSelected] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [upto, setUpto] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [showAllowed, setShowAllowed] = useState(false); // beginners: only what happened
  const total = graph.data?.path.length ?? 0;

  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => {
      setUpto((u) => {
        const next = (u ?? 0) + 1;
        if (next >= total) {
          setPlaying(false);
          return null;
        }
        return next;
      });
    }, REPLAY_MS);
    return () => window.clearInterval(timer);
  }, [playing, total]);

  const live = upto === null;
  const built = useMemo(
    () =>
      graph.data
        ? toReactFlow(graph.data, upto, selected, showAllowed, live)
        : null,
    [graph.data, upto, selected, showAllowed, live],
  );

  if (graph.isPending)
    return <p className="text-sm text-slate-700">Loading the agent flow…</p>;
  if (!graph.data || !built)
    return (
      <p role="alert" className="card text-sm text-red-800">
        Could not load the agent flow: {describeError(graph.error).message}
      </p>
    );

  const g = graph.data;
  const step = upto ?? total;
  const lastShown = built.view.shown.at(-1);

  return (
    <section className="flex flex-col gap-3" aria-label="Agent flow">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-base font-medium text-slate-900" aria-live="polite">
          {headline(g, built.view.current, live)}
        </p>
        {incidentId && (
          <button
            type="button"
            className="btn-primary"
            disabled={runAgent.isPending || g.running}
            onClick={() => runAgent.mutate()}
          >
            {runAgent.isPending ? "The agent is working…" : "Run the agent"}
          </button>
        )}
      </div>
      {runAgent.error && (
        <p role="alert" className="text-sm text-red-800">
          {describeError(runAgent.error).message}
        </p>
      )}

      {total > 0 && (
        <div
          className="flex flex-wrap items-center gap-2 text-sm"
          aria-label="Replay"
        >
          <button
            type="button"
            className="rounded border border-slate-300 bg-white px-2 py-1"
            onClick={() => {
              setUpto(playing ? upto : upto === null ? 0 : upto);
              setPlaying(!playing);
            }}
          >
            {playing
              ? "⏸ Pause"
              : upto === null
                ? "▶ Replay step by step"
                : "▶ Continue"}
          </button>
          <button
            type="button"
            className="rounded border border-slate-300 bg-white px-2 py-1 disabled:opacity-40"
            disabled={step <= 0}
            onClick={() => {
              setPlaying(false);
              setUpto(Math.max(0, step - 1));
            }}
            aria-label="Previous step"
          >
            ◀
          </button>
          <button
            type="button"
            className="rounded border border-slate-300 bg-white px-2 py-1 disabled:opacity-40"
            disabled={upto === null}
            onClick={() => {
              setPlaying(false);
              setUpto(step + 1 >= total ? null : step + 1);
            }}
            aria-label="Next step"
          >
            ▶
          </button>
          <input
            type="range"
            min={0}
            max={total}
            value={step}
            aria-label="Step"
            onChange={(e) => {
              setPlaying(false);
              const v = Number(e.target.value);
              setUpto(v >= total ? null : v);
            }}
          />
          <span className="text-slate-700">
            Step {step} of {total}
            {lastShown && upto !== null ? `: ${lastShown.reason}` : ""}
          </span>
          {upto !== null && (
            <button
              type="button"
              className="text-xs text-slate-600 underline"
              onClick={() => {
                setPlaying(false);
                setUpto(null);
              }}
            >
              show everything
            </button>
          )}
          <label className="ml-auto flex items-center gap-1 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={showAllowed}
              onChange={(e) => setShowAllowed(e.target.checked)}
            />
            show allowed moves not taken
          </label>
        </div>
      )}

      <div className="grid gap-3 lg:grid-cols-[1fr_340px]">
        <div className="h-[640px] rounded-lg border border-slate-300 bg-white">
          <ReactFlow
            key={incidentId ?? "map"}
            nodes={built.nodes}
            edges={built.edges}
            nodeTypes={nodeTypes}
            onNodeClick={(_, n) => setSelected(n.id === selected ? null : n.id)}
            onNodeMouseEnter={(_, n) => setHovered(n.id)}
            onNodeMouseLeave={() => setHovered(null)}
            onPaneClick={() => setSelected(null)}
            nodesConnectable={false}
            elementsSelectable={false}
            zoomOnScroll={false}
            panOnScroll
            fitView
            fitViewOptions={{ padding: 0.12 }}
            minZoom={0.3}
            maxZoom={1.6}
          >
            <Background gap={24} color="#e2e8f0" />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
        {(hovered ?? selected) ? (
          <NodePanel
            graph={g}
            nodeId={(hovered ?? selected) as string}
            shown={built.view.shown}
            onClose={() => {
              setSelected(null);
              setHovered(null);
            }}
          />
        ) : (
          <aside className="flex flex-col gap-2 rounded-lg border border-dashed border-slate-300 p-3 text-sm text-slate-700">
            <p className="font-medium text-slate-900">How to read this</p>
            <p>
              Each box is one specialist agent. Arrows show the order the work
              went in, numbered step by step. A ↩ arrow means the work went back
              to an earlier step, for example re-planning when users did not
              recover.
            </p>
            <p>
              The Supervisor decides every move. The AI may suggest a move, but
              only moves in the rule table are allowed; a refused suggestion
              shows as a red dashed arrow.
            </p>
            <p className="font-medium">
              Point at any box to see everything it produced; click to keep it
              open.
            </p>
            {g.runs.length > 0 && (
              <ul className="mt-1 text-xs text-slate-600">
                {g.runs.map((r) => (
                  <li key={r.id}>
                    {r.id}: {r.status.replaceAll("_", " ")}
                    {r.autonomy_level ? ` · autonomy ${r.autonomy_level}` : ""}
                    {r.runtime ? ` · ${r.runtime}` : ""}
                  </li>
                ))}
              </ul>
            )}
          </aside>
        )}
      </div>
      <Legend />
      {built.view.shown.length > 0 && (
        <section
          aria-label="Every step's output"
          className="flex flex-col gap-1"
        >
          <h3 className="text-sm font-semibold text-slate-900">
            Every step and what it produced
          </h3>
          <ol className="flex flex-col divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white text-sm">
            {built.view.shown.map((p) => {
              const label = g.nodes.find((n) => n.id === p.to)?.label ?? p.to;
              return (
                <li
                  key={p.step}
                  className="flex flex-col gap-0.5 px-3 py-2 sm:flex-row sm:gap-3"
                >
                  <span className="w-44 shrink-0 font-medium text-slate-900">
                    {p.step}. {label}
                    <span className="ml-1 text-xs font-normal text-slate-500">
                      (
                      {p.by === "agent"
                        ? "agent"
                        : p.by === "human"
                          ? "person"
                          : "worker"}
                      {p.backward ? ", went back" : ""})
                    </span>
                  </span>
                  <span className="text-slate-800">
                    {stepOutput(p)}
                    {!p.allowed && p.suggested && (
                      <span className="ml-1 text-xs text-red-700">
                        (AI suggested {p.suggested}; refused by code)
                      </span>
                    )}
                  </span>
                </li>
              );
            })}
          </ol>
        </section>
      )}
    </section>
  );
}
