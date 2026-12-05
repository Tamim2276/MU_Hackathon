"use client";

import { useState } from "react";

import { useScenarios, useStartRun } from "@/api/hooks";
import type { Reading, ScenarioInfo } from "@/api/types";
import { ActAs } from "@/components/ActAs";
import { useRole } from "@/components/RoleProvider";
import { Term } from "@/components/Term";
import { describeError, useToast } from "@/components/Toast";
import { can, whoCan } from "@/lib/permissions";
import { useMode } from "@/lib/prefs";

import { RunProgress } from "./RunProgress";

export const KIND_TEXT: Record<ScenarioInfo["kind"], string> = {
  part1: "A short incident (5 minutes of traffic)",
  advanced: "A slower problem hidden in 3 days of telemetry",
  variant: "A twist on another scenario",
  agentic: "The AI agent handles it from start to end",
};

const SPEEDS = [1, 10, 30, 60];

export function RunSample({
  dataset,
  datasetLabel,
}: {
  dataset: string;
  datasetLabel: string;
}) {
  const { role } = useRole();
  const [mode] = useMode();
  const { showError } = useToast();
  const scenarios = useScenarios(dataset);
  const start = useStartRun();
  const [reading, setReading] = useState<"corrected" | "part1">("corrected");
  const [speed, setSpeed] = useState(10);
  const [started, setStarted] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const allowed = can(role, "replay_scenario");
  const expert = mode === "expert";

  const run = (s: ScenarioInfo) => {
    const r: Reading = s.readings.includes(reading) ? reading : s.readings[0];
    start.mutate(
      {
        scenario: s.id,
        reading: r,
        speed,
        ...(dataset !== "bundled" ? { dataset } : {}),
      },
      { onSuccess: (created) => setStarted(created.id), onError: showError },
    );
  };

  const list = scenarios.data ?? [];
  const shown =
    expert || showAll ? list : list.filter((s) => s.kind === "part1");

  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-slate-700">
        Pick a recorded incident and press <strong>Run</strong>. The app replays
        it{" "}
        {speed === 10
          ? "10× faster (5 minutes in 30 seconds)"
          : `${speed}× faster`}{" "}
        and finds the problem by itself. Data: <strong>{datasetLabel}</strong>.
      </p>
      <ActAs permission="replay_scenario" verb="run a sample" />
      {expert && (
        <div className="flex flex-wrap gap-4 text-sm">
          <label className="flex items-center gap-2">
            Reading
            <select
              aria-label="Reading"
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
              value={speed}
              onChange={(e) => setSpeed(Number(e.target.value))}
            >
              {SPEEDS.map((s) => (
                <option key={s} value={s}>
                  {s}×
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {started && <RunProgress runId={started} autoOpen={!expert} />}
      {scenarios.isPending && (
        <p className="text-sm text-slate-700">Loading the samples…</p>
      )}
      {scenarios.error && (
        <p role="alert" className="text-sm text-red-800">
          Could not load the samples: {describeError(scenarios.error).message}
        </p>
      )}
      {scenarios.data && list.length === 0 && (
        <p className="text-sm text-slate-700">
          This <Term term="dataset" /> has no scenarios. Pick another one in
          step ②.
        </p>
      )}
      <ul className="grid gap-2 md:grid-cols-2" aria-label="Samples">
        {shown.map((s) => (
          <li
            key={s.id}
            className="card card-hover flex items-center justify-between gap-3 px-4 py-3"
          >
            <span className="flex flex-col">
              <span>
                <span className="font-mono font-semibold">{s.id}</span> ·{" "}
                {s.title}
              </span>
              <span className="text-xs text-slate-700">
                {KIND_TEXT[s.kind]}
                {expert && s.requirements.length > 0
                  ? ` · ${s.requirements.join(" ")}`
                  : ""}
              </span>
            </span>
            <button
              type="button"
              className="btn-primary"
              aria-label={`Run ${s.id}`}
              disabled={!allowed || start.isPending}
              title={allowed ? undefined : whoCan("replay_scenario")}
              onClick={() => run(s)}
            >
              Run
            </button>
          </li>
        ))}
      </ul>
      {!expert && list.length > shown.length && (
        <button
          type="button"
          className="self-start text-sm text-emerald-800 underline"
          onClick={() => setShowAll(true)}
        >
          Show all {list.length} samples
        </button>
      )}
    </div>
  );
}
