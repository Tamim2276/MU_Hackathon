"use client";

import Link from "next/link";
import { useState } from "react";

import { useRuns, useScenarios, useStartRun } from "@/api/hooks";
import type { Reading, ScenarioInfo } from "@/api/types";
import { useRole } from "@/components/RoleProvider";
import { useToast } from "@/components/Toast";
import { can, whoCan } from "@/lib/permissions";

import { RunsTable } from "./RunsTable";

const GROUPS: { kind: ScenarioInfo["kind"]; title: string }[] = [
  { kind: "part1", title: "Part I — scenarios A–H (5-minute fixtures)" },
  {
    kind: "advanced",
    title: "Part II — scenarios I–Q (72 hours of telemetry)",
  },
  { kind: "variant", title: "Part II — variants" },
  { kind: "agentic", title: "Agentic — scenario R" },
];
const SPEEDS = [1, 10, 30, 60];

export function ScenarioRunner() {
  const { role } = useRole();
  const { showError } = useToast();
  const scenarios = useScenarios();
  const runs = useRuns();
  const start = useStartRun();
  const [reading, setReading] = useState<"corrected" | "part1">("corrected");
  const [speed, setSpeed] = useState(10);
  const [started, setStarted] = useState<string | null>(null);
  const allowed = can(role, "replay_scenario");

  const replay = (s: ScenarioInfo) => {
    // Part I scenarios take the chosen reading when the scenario has it; others use their only reading.
    const r: Reading = s.readings.includes(reading) ? reading : s.readings[0];
    start.mutate(
      { scenario: s.id, reading: r, speed },
      { onSuccess: (run) => setStarted(run.id), onError: showError },
    );
  };

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Scenarios</h1>

      <div className="flex flex-wrap items-center gap-4 rounded border border-slate-200 bg-white p-3 text-sm">
        <label className="flex items-center gap-2">
          Reading
          <select
            aria-label="Reading"
            className="rounded border px-2 py-1"
            value={reading}
            onChange={(e) =>
              setReading(e.target.value === "part1" ? "part1" : "corrected")
            }
          >
            <option value="corrected">corrected (default, §17)</option>
            <option value="part1">Part I (original)</option>
          </select>
        </label>
        <label className="flex items-center gap-2">
          Speed
          <select
            aria-label="Speed"
            className="rounded border px-2 py-1"
            value={speed}
            onChange={(e) => setSpeed(Number(e.target.value))}
          >
            {SPEEDS.map((s) => (
              <option key={s} value={s}>
                {s}× {s === 10 ? "(5 min in 30 s)" : ""}
              </option>
            ))}
          </select>
        </label>
        {!allowed && (
          <span className="text-amber-700">{whoCan("replay_scenario")}</span>
        )}
      </div>

      {started && (
        <p role="status" className="rounded bg-emerald-50 p-3 text-sm">
          {started} started. The{" "}
          <Link className="underline" href="/">
            dashboard
          </Link>{" "}
          fills as the scenario clock runs.
        </p>
      )}

      {scenarios.isPending && (
        <p className="text-slate-500">Loading scenarios…</p>
      )}
      {scenarios.error && (
        <p role="alert">Could not load scenarios: {scenarios.error.message}</p>
      )}
      {scenarios.data &&
        GROUPS.map((g) => {
          const items = scenarios.data.filter((s) => s.kind === g.kind);
          if (items.length === 0) return null;
          return (
            <section key={g.kind} aria-label={g.title}>
              <h2 className="mb-2 text-sm font-semibold text-slate-600 uppercase">
                {g.title}
              </h2>
              <ul className="grid gap-2 md:grid-cols-2">
                {items.map((s) => (
                  <li
                    key={s.id}
                    className="flex items-center justify-between rounded border bg-white px-3 py-2"
                  >
                    <span>
                      <span className="font-mono font-semibold">{s.id}</span>{" "}
                      {s.title}
                      <span className="ml-2 text-xs text-slate-500">
                        {s.requirements.join(" ")}
                      </span>
                    </span>
                    <button
                      type="button"
                      disabled={!allowed || start.isPending}
                      title={
                        allowed ? `Replay ${s.id}` : whoCan("replay_scenario")
                      }
                      aria-label={`Replay ${s.id}`}
                      onClick={() => replay(s)}
                      className="rounded bg-emerald-600 px-3 py-1 text-white disabled:bg-slate-300"
                    >
                      Replay
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}

      <section aria-label="Runs">
        <h2 className="mb-2 text-sm font-semibold text-slate-600 uppercase">
          Runs
        </h2>
        {runs.data && <RunsTable runs={runs.data} />}
        {runs.error && (
          <p role="alert">Could not load runs: {runs.error.message}</p>
        )}
      </section>
    </div>
  );
}
