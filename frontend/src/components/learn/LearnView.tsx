"use client";

import Link from "next/link";
import { useState } from "react";

import {
  notServed,
  useCalibration,
  useCorrections,
  useGenerateReview,
  useReview,
} from "@/api/agent";
import { useIncidents } from "@/api/hooks";
import { useRole } from "@/components/RoleProvider";
import { StatusBadge } from "@/components/StatusBadge";
import { describeError, useToast } from "@/components/Toast";
import { count, pct } from "@/lib/format";
import { can, whoCan } from "@/lib/permissions";
import { toBstDateTime } from "@/lib/time";

function Stat({
  label,
  value,
  sub,
}: {
  label: string;
  value: string;
  sub: string;
}) {
  return (
    <div className="flex flex-col gap-1">
      <span className="label-caps">{label}</span>
      <span className="text-2xl font-semibold text-slate-900">{value}</span>
      <span className="text-xs text-slate-700">{sub}</span>
    </div>
  );
}

function why(err: unknown, what: string): string {
  return notServed(err)
    ? `${what} is not on this API yet (lands with Y10 / R14).`
    : `Could not load ${what}: ${describeError(err).message}`;
}

export function show(v: unknown): string {
  if (v === null || v === undefined) return "—";
  return typeof v === "string" ? v : JSON.stringify(v);
}

function ReviewPanel() {
  const { role } = useRole();
  const { showError } = useToast();
  const incidents = useIncidents("/incidents?status=RESOLVED");
  const [chosen, setChosen] = useState<string>("");
  const id = chosen || incidents.data?.[0]?.id || "";
  const review = useReview(id || null);
  const generate = useGenerateReview(id);
  const allowed = can(role, "close_incident");
  return (
    <section
      className="card flex flex-col gap-3"
      aria-label="Post-incident review"
    >
      <div className="flex flex-wrap items-end justify-between gap-2">
        <h2 className="text-lg font-semibold text-slate-900">
          Post-incident review
        </h2>
        <div className="flex flex-wrap items-end gap-2">
          <label className="flex flex-col gap-1 text-sm">
            <span className="label-caps">Resolved incident</span>
            <select
              aria-label="Review incident"
              value={id}
              onChange={(e) => setChosen(e.target.value)}
            >
              {(incidents.data ?? []).length === 0 && (
                <option value="">none resolved yet</option>
              )}
              {(incidents.data ?? []).map((i) => (
                <option key={i.id} value={i.id}>
                  {i.id} · {i.service}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="btn-primary"
            disabled={!id || !allowed || generate.isPending}
            title={allowed ? undefined : whoCan("close_incident")}
            onClick={() => generate.mutate({}, { onError: showError })}
          >
            {generate.isPending ? "Generating…" : "Generate"}
          </button>
        </div>
      </div>
      {!id ? (
        <p className="text-sm text-slate-700">
          Reviews are written for closed incidents; none is resolved yet.
        </p>
      ) : review.data ? (
        <>
          <p className="text-xs text-slate-700">
            {review.data.incident_id} · written by {review.data.generated_by} ·{" "}
            {toBstDateTime(review.data.created_at)}
          </p>
          <pre className="whitespace-pre-wrap rounded-md border border-slate-300 bg-slate-50 p-3 text-sm text-slate-900">
            {review.data.markdown}
          </pre>
        </>
      ) : review.isPending ? (
        <p className="text-sm text-slate-700">Loading…</p>
      ) : (
        <p className="text-sm text-slate-800">
          {why(review.error, "the review")}
        </p>
      )}
    </section>
  );
}

export function LearnView() {
  const calibration = useCalibration();
  const corrections = useCorrections();
  const c = calibration.data;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-baseline justify-between">
        <h1 className="text-2xl font-semibold text-slate-900">Learn</h1>
        <p className="muted text-sm">
          How good our attributions are, and what people corrected
        </p>
      </div>
      <section className="card flex flex-col gap-3" aria-label="Calibration">
        <h2 className="text-lg font-semibold text-slate-900">Calibration</h2>
        {c ? (
          <>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              <Stat
                label="Attribution precision"
                value={pct(c.attribution_precision)}
                sub={`correct of ${count(c.attributions)} attributions made`}
              />
              <Stat
                label="Correct abstention"
                value={pct(c.correct_abstention_rate)}
                sub={`right of ${count(c.abstentions)} times we declined`}
              />
              <Stat
                label="Evidence-path validity"
                value={pct(c.evidence_path_validity)}
                sub={`of ${count(c.evidence_links)} evidence links resolve`}
              />
            </div>
            <p className="text-xs text-slate-700">
              Ground truth: operator confirmations / corrections and our
              labelled scenarios
              {c.truth_sources
                ? ` (${Object.entries(c.truth_sources)
                    .map(([k, n]) => `${k} ${n}`)
                    .join(", ")})`
                : ""}
              .
              {c.computed_at
                ? ` Computed ${toBstDateTime(c.computed_at)}.`
                : ""}{" "}
              No confidence percentage is ever shown as a probability.
            </p>
          </>
        ) : calibration.isPending ? (
          <p className="text-sm text-slate-700">Loading…</p>
        ) : (
          <p className="text-sm text-slate-800">
            {why(calibration.error, "calibration")}
          </p>
        )}
      </section>

      <section className="card flex flex-col gap-2" aria-label="Corrections">
        <h2 className="text-lg font-semibold text-slate-900">
          Operator corrections — and where they were reused
        </h2>
        {corrections.data ? (
          corrections.data.length === 0 ? (
            <p className="text-sm text-slate-700">
              No corrections recorded yet. Correct a cause on an incident&apos;s
              Cause tab.
            </p>
          ) : (
            <ul className="flex flex-col">
              {corrections.data.map((x) => (
                <li
                  key={x.id}
                  className="flex flex-col gap-1 border-t border-slate-200 py-2 text-sm first:border-t-0"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-semibold">{x.id}</span>
                    <StatusBadge tone={x.active ? "ok" : "unknown"}>
                      {x.active ? "active" : "inactive"}
                    </StatusBadge>
                    <span>
                      {x.target_kind}: {show(x.before)} → {show(x.after)}
                    </span>
                    <Link
                      href={`/incidents/${encodeURIComponent(x.incident_id)}`}
                      className="font-mono text-emerald-800 hover:underline"
                    >
                      {x.incident_id}
                    </Link>
                  </div>
                  <p className="text-slate-800">
                    {x.rationale} — {x.actor} ({x.role}),{" "}
                    {toBstDateTime(x.created_at)}
                    {x.pattern ? ` · pattern: ${x.pattern}` : ""}
                  </p>
                  <p className="text-slate-700">
                    Reused in:{" "}
                    {x.reused_in && x.reused_in.length > 0
                      ? x.reused_in.map((id, n) => (
                          <span key={id}>
                            {n > 0 && ", "}
                            <Link
                              href={`/incidents/${encodeURIComponent(id)}`}
                              className="font-mono text-emerald-800 hover:underline"
                            >
                              {id}
                            </Link>
                          </span>
                        ))
                      : "not yet"}
                  </p>
                </li>
              ))}
            </ul>
          )
        ) : corrections.isPending ? (
          <p className="text-sm text-slate-700">Loading…</p>
        ) : (
          <p className="text-sm text-slate-800">
            {why(corrections.error, "corrections")}
          </p>
        )}
      </section>

      <ReviewPanel />
    </div>
  );
}
