"use client";

import { useRef, useState } from "react";

import {
  checkFixtureText,
  DatasetError,
  isValidSeed,
  useDatasets,
  useDeleteDataset,
  useGenerateDataset,
  useUploadDataset,
  type Dataset,
  type FieldProblem,
} from "@/api/datasets";
import { Term } from "@/components/Term";
import { describeError } from "@/components/Toast";
import { toBstDateTime } from "@/lib/time";

function Problems({ items, label }: { items: FieldProblem[]; label: string }) {
  if (items.length === 0) return null;
  return (
    <ul
      aria-label={label}
      className="flex flex-col gap-1 rounded-md border border-red-700 bg-red-50 p-2 text-sm"
    >
      {items.map((p, n) => (
        <li key={n}>
          <span className="font-mono font-semibold">{p.field}</span>:{" "}
          {p.problem}
        </li>
      ))}
    </ul>
  );
}

function errorOf(err: unknown): { message: string; problems: FieldProblem[] } {
  if (err instanceof DatasetError)
    return { message: err.message, problems: err.errors };
  return { message: describeError(err).message, problems: [] };
}

export function datasetText(d: Dataset): string {
  if (d.source === "bundled") return d.label || "Organiser data";
  return d.label || d.id;
}

function Generate({ onCreated }: { onCreated: (d: Dataset) => void }) {
  const generate = useGenerateDataset();
  const [seed, setSeed] = useState("7");
  const valid = isValidSeed(seed);
  const failure = generate.error ? errorOf(generate.error) : null;
  return (
    <div className="flex flex-col gap-2">
      <h3 className="font-semibold text-slate-900">
        Generate with a <Term term="seed" />
      </h3>
      <p className="text-sm text-slate-700">
        Any whole number gives a new set of 35 incidents the app has never seen.
        The same number always gives the same data.
      </p>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1 text-sm">
          <span className="label-caps">Seed</span>
          <input
            aria-label="Seed"
            inputMode="numeric"
            className="w-32"
            value={seed}
            onChange={(e) => setSeed(e.target.value)}
          />
        </label>
        <button
          type="button"
          className="btn-primary"
          disabled={!valid || generate.isPending}
          onClick={() =>
            generate.mutate(Number(seed.trim()), { onSuccess: onCreated })
          }
        >
          {generate.isPending ? "Generating…" : "Generate"}
        </button>
      </div>
      {!valid && seed.trim() !== "" && (
        <p className="text-sm text-red-800">
          Use a whole number, e.g. 7 or 42.
        </p>
      )}
      {failure && (
        <>
          <p role="alert" className="text-sm text-red-800">
            {failure.message}
          </p>
          <Problems items={failure.problems} label="Generate problems" />
        </>
      )}
    </div>
  );
}

function Upload({ onCreated }: { onCreated: (d: Dataset) => void }) {
  const upload = useUploadDataset();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [name, setName] = useState<string | null>(null);
  const [local, setLocal] = useState<FieldProblem[]>([]);
  const failure = upload.error ? errorOf(upload.error) : null;

  const take = async (file: File | undefined) => {
    if (!file) return;
    setName(file.name);
    upload.reset();
    const problems = checkFixtureText(await file.text());
    setLocal(problems);
    if (problems.length === 0) upload.mutate(file, { onSuccess: onCreated });
  };

  return (
    <div className="flex flex-col gap-2">
      <h3 className="font-semibold text-slate-900">Upload a file</h3>
      <p className="text-sm text-slate-700">
        One fixture file (.json) in the organisers&apos; format.
      </p>
      <div
        role="button"
        tabIndex={0}
        aria-label="Drop a fixture file here or choose one"
        onClick={() => input.current?.click()}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") input.current?.click();
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          void take(e.dataTransfer.files?.[0]);
        }}
        className={`flex min-h-24 cursor-pointer flex-col items-center justify-center rounded-md border-2 border-dashed p-4 text-sm ${
          over
            ? "border-emerald-700 bg-emerald-50"
            : "border-slate-400 bg-slate-50 hover:bg-slate-100"
        }`}
      >
        <span className="font-semibold">Drop a .json file here</span>
        <span className="text-slate-700">or click to choose one</span>
        {name && (
          <span className="mt-1 font-mono text-xs">
            {upload.isPending ? `Uploading ${name}…` : name}
          </span>
        )}
      </div>
      <input
        ref={input}
        type="file"
        accept=".json,application/json"
        aria-label="Fixture file"
        className="hidden"
        onChange={(e) => void take(e.target.files?.[0])}
      />
      <Problems items={local} label="File problems" />
      {failure && (
        <>
          <p role="alert" className="text-sm text-red-800">
            {failure.message}
          </p>
          <Problems items={failure.problems} label="Upload problems" />
        </>
      )}
      {upload.isSuccess && (
        <p className="text-sm text-emerald-800">
          Uploaded. It is now selected below.
        </p>
      )}
    </div>
  );
}

/** Step ②: pick, generate or upload a dataset (contract C2). */
export function NewData({
  dataset,
  onPick,
}: {
  dataset: string;
  onPick: (id: string, label: string) => void;
}) {
  const list = useDatasets();
  const remove = useDeleteDataset();
  const items = list.data?.items ?? [];
  const created = (d: Dataset) => onPick(d.id, datasetText(d));
  return (
    <div className="flex flex-col gap-4">
      <label className="flex flex-col gap-1 text-sm">
        <span className="label-caps">
          <Term term="dataset">Data to use</Term>
        </span>
        <select
          aria-label="Dataset"
          value={dataset}
          onChange={(e) => {
            const d = items.find((x) => x.id === e.target.value);
            onPick(e.target.value, d ? datasetText(d) : e.target.value);
          }}
        >
          {items.map((d) => (
            <option key={d.id} value={d.id}>
              {datasetText(d)}
              {d.scenarios ? ` · ${d.scenarios} scenarios` : ""}
            </option>
          ))}
        </select>
      </label>
      {list.error && (
        <p role="alert" className="text-sm text-red-800">
          Could not load datasets: {describeError(list.error).message}
        </p>
      )}
      {list.data && !list.data.served && (
        <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-slate-900">
          Generating and uploading data is not on this server yet; only the
          organisers&apos; data can be used for now.
        </p>
      )}
      <div className="grid gap-6 md:grid-cols-2">
        <Generate onCreated={created} />
        <Upload onCreated={created} />
      </div>
      {items.filter((d) => d.source !== "bundled").length > 0 && (
        <ul aria-label="Your datasets" className="flex flex-col text-sm">
          {items
            .filter((d) => d.source !== "bundled")
            .map((d) => (
              <li
                key={d.id}
                className="flex flex-wrap items-center gap-2 border-t border-slate-200 py-1"
              >
                <span className="font-mono">{d.id}</span>
                <span>{datasetText(d)}</span>
                <span className="text-xs text-slate-700">
                  {toBstDateTime(d.created_at)}
                </span>
                <button
                  type="button"
                  className="ml-auto text-sm text-red-800 underline"
                  aria-label={`Delete ${d.id}`}
                  disabled={remove.isPending}
                  onClick={() =>
                    remove.mutate(d.id, {
                      onSuccess: () => {
                        if (d.id === dataset)
                          onPick("bundled", "Organiser data");
                      },
                    })
                  }
                >
                  Delete
                </button>
              </li>
            ))}
        </ul>
      )}
    </div>
  );
}
