"use client";

import { useState } from "react";

import type { Dataset } from "@/api/datasets";

import { CustomIncident } from "./CustomIncident";
import { datasetText, NewData } from "./NewData";
import { RunSample } from "./RunSample";

function Step({
  n,
  title,
  lead,
  children,
}: {
  n: string;
  title: string;
  lead: string;
  children: React.ReactNode;
}) {
  return (
    <section aria-label={title} className="card flex flex-col gap-3 p-5">
      <div className="flex items-start gap-3">
        <span
          aria-hidden
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-emerald-700 text-lg font-bold text-white"
        >
          {n}
        </span>
        <div>
          <h2 className="text-xl font-semibold text-slate-900">{title}</h2>
          <p className="text-sm text-slate-700">{lead}</p>
        </div>
      </div>
      {children}
    </section>
  );
}

/** Try it (final plan, track 3, step 1): run a sample, use new data, or describe your own incident. */
export function TryIt() {
  const [dataset, setDataset] = useState("bundled");
  const [label, setLabel] = useState("Organiser data");
  const pick = (id: string, text: string) => {
    setDataset(id);
    setLabel(text);
  };
  const created = (d: Dataset) => pick(d.id, datasetText(d));
  return (
    <div className="flex flex-col gap-5">
      <div>
        <h1 className="text-2xl font-semibold text-slate-900">Try it</h1>
        <p className="text-slate-700">
          Make an incident happen, then watch the AI find the cause and propose
          a fix you approve.
        </p>
      </div>
      <Step
        n="①"
        title="Run a sample"
        lead="The quickest way: replay a recorded incident."
      >
        <RunSample dataset={dataset} datasetLabel={label} />
      </Step>
      <Step
        n="②"
        title="Use new data"
        lead="Prove nothing is hard-coded: generate a fresh set from any number, or upload a file. Then run it in step ①."
      >
        <NewData dataset={dataset} onPick={pick} />
      </Step>
      <Step
        n="③"
        title="Create your own incident"
        lead="Describe a problem in a form; the platform builds the data, runs it and opens the incident."
      >
        <CustomIncident onCreated={created} />
      </Step>
    </div>
  );
}
