"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { apiFetch } from "@/api/client";
import { useEvidenceItem } from "@/api/hooks";
import type { EvidenceLookup } from "@/api/types";
import { useRole } from "@/components/RoleProvider";
import { StatusBadge } from "@/components/StatusBadge";
import { describeError } from "@/components/Toast";
import { UntrustedText } from "@/components/UntrustedText";
import { toBstDateTime } from "@/lib/time";

type Obj = Record<string, unknown>;

const TIME_KEYS = new Set([
  "ts",
  "at",
  "start",
  "end",
  "window_start",
  "window_end",
  "committed_at",
  "merged_at",
  "synced_at",
]);

function show(key: string, v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (TIME_KEYS.has(key) && typeof v === "string") return toBstDateTime(v);
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

/** Plain field list; fields named as untrusted are shown with UntrustedText instead. */
export function Fields({ item, skip }: { item: Obj; skip: string[] }) {
  const rows = Object.entries(item).filter(
    ([k]) => !skip.includes(k) && k !== "raw",
  );
  return (
    <dl className="grid grid-cols-[12rem_1fr] gap-x-3 gap-y-1 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="label-caps pt-0.5">{k}</dt>
          <dd className="font-mono break-all text-slate-900">{show(k, v)}</dd>
        </div>
      ))}
    </dl>
  );
}

type QueryResult = {
  count: number;
  refs: (string | null)[];
  backend: string;
  adapter_query: string;
  gaps: string[];
};

export function EvidenceView({
  runId,
  refId,
}: {
  runId: string;
  refId: string;
}) {
  const { role } = useRole();
  const q = useEvidenceItem(runId, refId);
  const [rerun, setRerun] = useState<QueryResult | string | null>(null);

  if (q.isPending)
    return <p className="text-sm text-slate-700">Loading {refId}…</p>;
  if (!q.data)
    return (
      <p role="alert" className="card text-red-800">
        Could not load {runId}/{refId}: {describeError(q.error).message}
      </p>
    );
  const e: EvidenceLookup = q.data;
  const item = e.item as Obj;
  const untrusted = e.untrusted_fields ?? [];
  const related = (
    e as EvidenceLookup & {
      related?: { parent: string | null; children: string[] };
    }
  ).related;

  const runQuery = async () => {
    try {
      const r = await apiFetch<QueryResult>(
        `/query?${new URLSearchParams({ run_id: runId, q: e.query }).toString()}`,
        { role },
      );
      setRerun(r);
    } catch (err) {
      setRerun(describeError(err).message);
    }
  };
  const link = (ref: string) => (
    <Link
      key={ref}
      href={`/evidence/${encodeURIComponent(runId)}/${encodeURIComponent(ref)}`}
      className="font-mono text-emerald-800 hover:underline"
    >
      {ref}
    </Link>
  );

  return (
    <div className="flex flex-col gap-4">
      <section className="card flex flex-col gap-3" aria-label="Evidence item">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="font-mono text-2xl font-semibold text-slate-900">
            {e.ref}
          </h1>
          <StatusBadge tone="info">{e.kind}</StatusBadge>
          <span className="text-sm text-slate-700">run {e.run_id}</span>
        </div>
        {e.kind === "change" &&
        (item.field || item.previous || item.current) ? (
          <p className="font-mono text-sm text-slate-900">
            {String(item.object_kind ?? "")}/{String(item.object_name ?? "")} ·{" "}
            {String(item.field ?? "")}: {String(item.previous ?? "—")} →{" "}
            <span className="font-semibold text-red-800">
              {String(item.current ?? "—")}
            </span>
          </p>
        ) : null}
        <Fields item={item} skip={untrusted} />
        {untrusted.map((f) => (
          <UntrustedText
            key={f}
            source={
              f === "message" && e.kind === "log"
                ? "Log line"
                : f === "message"
                  ? "Commit message"
                  : f
            }
            text={item[f] as string | null}
          />
        ))}
        {related && (
          <p className="flex flex-wrap gap-2 text-sm text-slate-900">
            <span className="font-semibold">Trace:</span> parent{" "}
            {related.parent ? link(related.parent) : "none (orphan or root)"} ·
            children{" "}
            {related.children.length ? related.children.map(link) : "none"}
          </p>
        )}
      </section>

      <section className="card flex flex-col gap-2" aria-label="Query">
        <h2 className="text-lg font-semibold text-slate-900">
          The query that finds it
        </h2>
        <code className="block overflow-x-auto rounded bg-slate-100 px-2 py-1 font-mono text-xs text-slate-800">
          {e.query}
        </code>
        <button
          type="button"
          className="btn-primary self-start"
          onClick={runQuery}
        >
          Re-run query
        </button>
        {typeof rerun === "string" && (
          <p role="alert" className="text-sm text-red-800">
            {rerun}
          </p>
        )}
        {rerun && typeof rerun !== "string" && (
          <p role="status" className="text-sm text-slate-900">
            {rerun.count} result(s) from {rerun.backend}:{" "}
            {rerun.refs.filter(Boolean).join(", ") || "—"}
            {rerun.gaps.length > 0 && ` · gaps: ${rerun.gaps.join("; ")}`}
          </p>
        )}
      </section>

      <section className="card flex flex-col gap-2" aria-label="Cited by">
        <h2 className="text-lg font-semibold text-slate-900">Cited by</h2>
        {e.cited_by.length === 0 ? (
          <p className="text-sm text-slate-700">
            No attribution cites this item.
          </p>
        ) : (
          <ul className="text-sm text-slate-900">
            {e.cited_by.map((c, n) => (
              <li key={n}>
                {c.incident_id ? (
                  <Link
                    href={`/incidents/${encodeURIComponent(c.incident_id)}`}
                    className="font-mono text-emerald-800 hover:underline"
                  >
                    {c.incident_id}
                  </Link>
                ) : (
                  "—"
                )}{" "}
                · {c.attribution_id} · {c.role} · {c.label}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

export function EvidenceFromRoute() {
  const p = useParams<{ run: string; ref: string }>();
  return (
    <EvidenceView
      runId={decodeURIComponent(p.run)}
      refId={decodeURIComponent(p.ref)}
    />
  );
}
