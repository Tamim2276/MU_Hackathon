"use client";

import {
  situationText,
  type AgentGraph,
  type MoveBy,
  type PathStep,
  type ToolCall,
} from "@/api/agentGraph";

const BY_TEXT: Record<MoveBy, string> = {
  agent: "the agent",
  human: "a person",
  worker: "the background worker",
};

function GuardrailBadges({ call }: { call: ToolCall }) {
  if (!call.guardrails.length) return null;
  const rejected = call.guardrails.filter((g) => g.verdict === "reject");
  const flagged = call.guardrails.filter((g) => g.verdict === "flag");
  return (
    <span className="text-[11px]">
      {rejected.length === 0 && flagged.length === 0 ? (
        <span className="text-emerald-700">
          ✓ passed {call.guardrails.length} guardrail check
          {call.guardrails.length === 1 ? "" : "s"}
        </span>
      ) : (
        <>
          {rejected.length > 0 && (
            <span className="text-red-700">
              ✗ blocked by{" "}
              {rejected.map((g) => `${g.layer}/${g.guard}`).join(", ")}{" "}
            </span>
          )}
          {flagged.length > 0 && (
            <span className="text-amber-700">⚑ flagged {flagged.length}</span>
          )}
        </>
      )}
    </span>
  );
}

function Visit({ p, labels }: { p: PathStep; labels: Record<string, string> }) {
  const from = labels[p.from] ?? p.from;
  return (
    <li className="rounded border border-slate-200 bg-white p-2 text-sm">
      <p className="font-medium text-slate-900">
        Step {p.step}: from {from}
        {p.situation ? ` (${situationText(p.situation)})` : ""}
      </p>
      <p className="text-xs text-slate-600">
        Decided by {BY_TEXT[p.by]}
        {p.run_id ? ` · agent run ${p.run_id}` : ""}
        {p.backward ? " · went back to an earlier step" : ""}
      </p>
      {!p.allowed && p.suggested && (
        <p className="mt-1 rounded bg-red-50 px-2 py-1 text-xs text-red-800">
          The AI suggested “{labels[p.suggested] ?? p.suggested}”, but the code
          does not allow that move here, so it used this one instead.
        </p>
      )}
      {p.reason && <p className="mt-1 text-xs text-slate-700">{p.reason}</p>}
      {p.did.length > 0 && (
        <ul className="mt-2 flex flex-col gap-1.5 border-t border-slate-100 pt-2">
          {p.did.map((d) => (
            <li key={d.step_no} className="text-xs text-slate-800">
              <span className="font-mono font-semibold">
                {d.tool ?? d.node}
              </span>
              {d.result && <> → {d.result}</>}
              <div className="flex flex-wrap gap-x-3 text-[11px] text-slate-500">
                <GuardrailBadges call={d} />
                {d.model && <span>by {d.model}</span>}
                <span>{d.duration_ms} ms</span>
                {d.tokens_in + d.tokens_out > 0 && (
                  <span>{d.tokens_in + d.tokens_out} tokens</span>
                )}
                {d.refs.length > 0 && (
                  <span>evidence: {d.refs.join(", ")}</span>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

/** What one box did, in plain words: every time it was reached, why, and the tools it called. */
export function NodePanel({
  graph,
  nodeId,
  shown,
  onClose,
}: {
  graph: AgentGraph;
  nodeId: string;
  shown: PathStep[];
  onClose: () => void;
}) {
  const node = graph.nodes.find((n) => n.id === nodeId);
  if (!node) return null;
  const labels = Object.fromEntries(graph.nodes.map((n) => [n.id, n.label]));
  const visits = shown.filter((p) => p.to === nodeId);
  return (
    <aside
      aria-label={`What ${node.label} did`}
      className="flex max-h-[640px] flex-col gap-2 overflow-y-auto rounded-lg border border-slate-300 bg-slate-50 p-3"
    >
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-base font-semibold text-slate-900">{node.label}</h3>
        <button
          type="button"
          onClick={onClose}
          className="text-xs text-slate-600 underline"
          aria-label="Close details"
        >
          close
        </button>
      </div>
      <p className="text-sm text-slate-700">{node.explain}</p>
      {node.id === "waiting_human" &&
        graph.human_ask &&
        graph.current === "waiting_human" && (
          <p className="rounded bg-amber-100 px-2 py-1 text-sm font-medium text-amber-900">
            What you can do now: {graph.human_ask}
          </p>
        )}
      {node.tools.length > 0 && (
        <p className="text-xs text-slate-600">
          Tools it is allowed to use:{" "}
          <span className="font-mono">{node.tools.join(", ")}</span>
        </p>
      )}
      {visits.length === 0 ? (
        <p className="text-sm text-slate-600">
          Not reached yet on this incident.
        </p>
      ) : (
        <ol className="flex flex-col gap-2">
          {visits.map((p) => (
            <Visit key={p.step} p={p} labels={labels} />
          ))}
        </ol>
      )}
    </aside>
  );
}
