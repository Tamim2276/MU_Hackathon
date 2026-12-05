"use client";

import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import clsx from "clsx";

import type { FlowNode } from "@/api/agentGraph";

import type { NodeState } from "./layout";

export type FlowNodeData = {
  node: FlowNode;
  state: NodeState;
  output?: string;
  selected: boolean;
  live: boolean;
};
export type FlowRFNode = Node<FlowNodeData, "flow">;

const ICON: Record<string, string> = {
  start: "🚨",
  supervisor: "🧭",
  triage: "🩺",
  investigator: "🔎",
  attribution: "🎯",
  impact: "👥",
  planner: "🗺️",
  executor: "🛠️",
  verifier: "✅",
  learner: "📘",
  waiting_human: "🙋",
  escalate: "📣",
  done: "🏁",
  stop: "⛔",
};

const hidden = "!h-2 !w-2 !min-h-0 !min-w-0 !border-0 !bg-transparent";

/** One box: the agent (or human gate / ending), how often it was reached, and whether it is current. */
export function FlowNodeCard({ data }: NodeProps<FlowRFNode>) {
  const { node, state, selected, live, output } = data;
  const visited = state.visits > 0;
  const hub = node.kind === "hub";
  const human = node.kind === "human";
  return (
    <div
      data-testid={`flow-node-${node.id}`}
      data-visited={visited ? "yes" : "no"}
      data-current={state.current ? "yes" : "no"}
      className={clsx(
        "relative w-[230px] cursor-pointer rounded-lg border-2 px-3 py-2 text-left shadow-sm transition",
        hub && "border-dashed border-slate-400 bg-slate-50",
        !hub && !visited && "border-slate-200 bg-white opacity-60",
        !hub && visited && !human && "border-indigo-500 bg-indigo-50",
        !hub && visited && human && "border-amber-500 bg-amber-50",
        state.current && "ring-4 ring-offset-1",
        state.current && (human ? "ring-amber-300" : "ring-indigo-300"),
        state.current && live && "animate-pulse",
        selected && "outline outline-2 outline-offset-2 outline-slate-900",
      )}
    >
      <Handle type="target" position={Position.Top} id="t" className={hidden} />
      <Handle
        type="source"
        position={Position.Bottom}
        id="b"
        className={hidden}
      />
      <Handle
        type="source"
        position={Position.Left}
        id="l-s"
        className={hidden}
      />
      <Handle
        type="target"
        position={Position.Left}
        id="l-t"
        className={hidden}
      />
      <Handle
        type="source"
        position={Position.Right}
        id="r-s"
        className={hidden}
      />
      <Handle
        type="target"
        position={Position.Right}
        id="r-t"
        className={hidden}
      />
      <div className="flex items-center gap-2">
        <span aria-hidden className="text-lg leading-none">
          {ICON[node.id] ?? "•"}
        </span>
        <span className="font-semibold text-slate-900">{node.label}</span>
      </div>
      {output ? (
        <p
          data-testid={`flow-output-${node.id}`}
          className="mt-1 line-clamp-3 rounded bg-white/90 px-1.5 py-1 text-[11px] leading-snug font-medium text-slate-900 ring-1 ring-slate-200"
        >
          {output}
        </p>
      ) : (
        <p className="mt-0.5 line-clamp-2 text-[11px] leading-snug text-slate-600">
          {hub
            ? "Decides every next step (AI suggests, code allows)"
            : node.explain}
        </p>
      )}
      {(state.steps.length > 0 || state.loops > 0) && (
        <div className="mt-1 flex flex-wrap gap-1 text-[10px] font-semibold">
          {state.steps.length > 0 && (
            <span className="rounded bg-white/80 px-1.5 py-0.5 text-slate-700 ring-1 ring-slate-300">
              step {state.steps.join(", ")}
            </span>
          )}
          {state.loops > 0 && (
            <span className="rounded bg-white/80 px-1.5 py-0.5 text-slate-700 ring-1 ring-slate-300">
              ↺ again ×{state.loops}
            </span>
          )}
        </div>
      )}
      {state.current && (
        <span className="absolute -top-2.5 right-2 rounded-full bg-slate-900 px-2 py-0.5 text-[10px] font-semibold text-white">
          {human ? "waiting here" : "now"}
        </span>
      )}
    </div>
  );
}
