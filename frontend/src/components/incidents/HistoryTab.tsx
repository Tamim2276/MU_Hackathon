"use client";

import { useState } from "react";

import { useHistory } from "@/api/hooks";
import { StatusBadge, type Tone } from "@/components/StatusBadge";
import { describeError } from "@/components/Toast";
import { toBstDateTime } from "@/lib/time";
import { changeText, eventTypes } from "@/lib/verify";

const BAD = [
  "refused",
  "failed",
  "escalated",
  "rejected",
  "timed_out",
  "guardrail",
  "injection",
];
const GOOD = ["verified", "resolved", "executed", "granted", "confirmed"];

export function eventTone(type: string): Tone {
  if (BAD.some((w) => type.includes(w))) return "bad";
  if (GOOD.some((w) => type.includes(w))) return "ok";
  if (type.includes("requested") || type.includes("replayed")) return "warn";
  return "info";
}

export function HistoryTab({ incidentId }: { incidentId: string }) {
  const q = useHistory(incidentId);
  const [type, setType] = useState("");
  if (q.isPending)
    return <p className="text-sm text-slate-700">Loading history…</p>;
  if (!q.data)
    return (
      <p role="alert" className="text-sm text-red-800">
        Could not load the history: {describeError(q.error).message}
      </p>
    );
  const events = [...q.data].sort((a, b) => a.seq - b.seq);
  const shown = type ? events.filter((e) => e.event_type === type) : events;
  return (
    <section className="card flex flex-col gap-3" aria-label="History">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            Decision history
          </h2>
          <p className="text-sm text-slate-700">
            Every decision is an event in the store — {events.length} so far.
            Nothing is overwritten.
          </p>
        </div>
        <label className="flex flex-col gap-1 text-sm">
          <span className="label-caps">Event type</span>
          <select
            aria-label="Event type"
            value={type}
            onChange={(e) => setType(e.target.value)}
          >
            <option value="">All</option>
            {eventTypes(events).map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </label>
      </div>
      <ol className="flex flex-col">
        {shown.map((e) => {
          const change = changeText(e.before, e.after);
          return (
            <li
              key={e.id}
              className="grid grid-cols-[11rem_1fr] gap-3 border-t border-slate-200 py-3 first:border-t-0"
            >
              <span className="text-sm text-slate-700">
                {toBstDateTime(e.at)}
              </span>
              <div className="flex flex-col gap-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs text-slate-700">#{e.seq}</span>
                  <StatusBadge tone={eventTone(e.event_type)}>
                    {e.event_type}
                  </StatusBadge>
                  <span className="text-sm text-slate-900">
                    {e.actor}
                    {e.role ? ` (${e.role})` : ""}
                  </span>
                </div>
                {e.note && <p className="text-sm text-slate-900">{e.note}</p>}
                {change && (
                  <p className="font-mono text-xs text-slate-700">{change}</p>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
