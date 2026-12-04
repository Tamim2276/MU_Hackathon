"use client";

import Link from "next/link";
import { useState } from "react";

import { ApiError } from "@/api/client";
import {
  useChangeEvent,
  useDecideAttribution,
  useIncidentAttribution,
} from "@/api/hooks";
import type { Attribution, ChangeEvent, EvidenceItem } from "@/api/types";
import { useRole } from "@/components/RoleProvider";
import { StatusBadge } from "@/components/StatusBadge";
import { describeError, useToast } from "@/components/Toast";
import { UntrustedText } from "@/components/UntrustedText";
import {
  buildConfirm,
  buildCorrection,
  buildDecline,
  correctionFrom,
  decisionTone,
  groupEvidence,
  supportTone,
  type CorrectionForm,
} from "@/lib/attribution";
import { can, whoCan } from "@/lib/permissions";
import { toBstDateTime } from "@/lib/time";

function Section({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className="card flex flex-col gap-3" aria-label={title}>
      <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
      {children}
    </section>
  );
}

function Row({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="grid grid-cols-[12rem_1fr] gap-2 text-sm">
      <dt className="label-caps pt-0.5">{label}</dt>
      <dd className="text-slate-900">{children}</dd>
    </div>
  );
}

export function evidenceHref(runId: string, ref: string): string {
  return `/evidence/${encodeURIComponent(runId)}/${encodeURIComponent(ref)}`;
}

export function principalText(p: ChangeEvent["author"]): string {
  return p ? `${p.id} (${p.kind})` : "unknown";
}

export function CauseSummary({ a }: { a: Attribution }) {
  return (
    <Section title="Cause">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge tone={decisionTone(a.decision)}>{a.decision}</StatusBadge>
        <StatusBadge tone={supportTone(a.support)}>
          support: {a.support}
        </StatusBadge>
        <StatusBadge tone="info">attribution {a.status}</StatusBadge>
        {a.influenced_by.map((cor) => (
          <StatusBadge key={cor} tone="info">
            influenced by {cor}
          </StatusBadge>
        ))}
      </div>
      {a.object_kind && a.object_name ? (
        <p className="font-mono text-lg font-semibold text-slate-900">
          {a.object_kind}/{a.object_name}
        </p>
      ) : (
        <p className="text-slate-800">No object named as the cause.</p>
      )}
      {a.changes.length > 0 && (
        <table className="w-full text-sm">
          <thead className="label-caps text-left">
            <tr>
              <th className="py-2">Changed field</th>
              <th>Old</th>
              <th>New</th>
            </tr>
          </thead>
          <tbody>
            {a.changes.map((c) => (
              <tr key={c.field} className="row-hover border-t border-slate-200">
                <td className="py-2 font-mono">{c.field}</td>
                <td className="font-mono">{c.previous ?? "—"}</td>
                <td className="font-mono font-semibold text-red-800">
                  {c.current ?? "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <dl className="flex flex-col gap-2">
        <Row label="Failure mode">{a.failure_mode}</Row>
        <Row label="Mechanism">{a.mechanism ?? "no mechanism matched"}</Row>
        <Row label="Why this decision">{a.reason}</Row>
        <Row label="Sources searched">
          {a.sources_searched.join(", ") || "—"}
        </Row>
        <Row label="Produced by">{a.produced_by}</Row>
        <Row label="As of">{toBstDateTime(a.as_of)}</Row>
      </dl>
    </Section>
  );
}

export function ChangeDetails({ runId, a }: { runId: string; a: Attribution }) {
  const q = useChangeEvent(runId, a.change_ref);
  if (!a.change_ref) return null;
  if (q.isPending)
    return (
      <p className="text-sm text-slate-700">Loading change {a.change_ref}…</p>
    );
  if (!q.data)
    return (
      <p role="alert" className="text-sm text-red-800">
        Could not load change {a.change_ref}: {describeError(q.error).message}
      </p>
    );
  const c = q.data.item;
  return (
    <Section title={`Change ${c.ref}`}>
      <dl className="flex flex-col gap-2">
        <Row label="Commit">
          <span className="font-mono">
            {c.sha ?? "no commit (not from Git)"}
          </span>
          <span className="text-slate-700"> · source {c.source}</span>
        </Row>
        <Row label="Where">
          <span className="font-mono">
            {[c.repo, c.path].filter(Boolean).join(" / ") || "—"}
          </span>
        </Row>
        <Row label="Author">{principalText(c.author)}</Row>
        <Row label="Merged by">{principalText(c.merged_by)}</Row>
        <Row label="Committed">{toBstDateTime(c.committed_at)}</Row>
        <Row label="Merged">{toBstDateTime(c.merged_at)}</Row>
        <Row label="Synced (live)">{toBstDateTime(c.synced_at)}</Row>
        <Row label="Emergency record">
          {c.is_emergency ? "yes" : "no"}
          {c.change_record ? ` · change record ${c.change_record}` : ""}
        </Row>
      </dl>
      <UntrustedText
        source="Commit message"
        text={c.message}
        flagged={a.injections.includes(c.ref)}
      />
    </Section>
  );
}

function EvidenceRow({
  item,
  runId,
  flagged,
}: {
  item: EvidenceItem;
  runId: string;
  flagged: boolean;
}) {
  return (
    <li className="flex flex-col gap-1 border-t border-slate-200 py-3 first:border-t-0">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <StatusBadge tone="info">{item.kind}</StatusBadge>
        {item.ref ? (
          <Link
            href={evidenceHref(runId, item.ref)}
            className="font-mono font-semibold text-emerald-800 hover:underline"
          >
            {item.ref}
          </Link>
        ) : (
          <span className="font-mono text-slate-700">no ref</span>
        )}
        <span className="text-slate-900">{item.label}</span>
        {flagged && (
          <StatusBadge tone="bad">
            injection attempt flagged — ignored
          </StatusBadge>
        )}
      </div>
      {item.query && (
        <code className="block overflow-x-auto rounded bg-slate-100 px-2 py-1 font-mono text-xs text-slate-800">
          {item.query}
        </code>
      )}
    </li>
  );
}

export function EvidenceList({ a }: { a: Attribution }) {
  const { supports, rulesOut, gaps } = groupEvidence(a.evidence);
  const flagged = (i: EvidenceItem) => !!i.ref && a.injections.includes(i.ref);
  const list = (items: EvidenceItem[]) => (
    <ul>
      {items.map((i, n) => (
        <EvidenceRow
          key={`${i.ref}-${n}`}
          item={i}
          runId={a.run_id}
          flagged={flagged(i)}
        />
      ))}
    </ul>
  );
  return (
    <Section title="Evidence (each item shows the query that finds it)">
      {supports.length > 0 ? (
        list(supports)
      ) : (
        <p className="text-sm text-slate-700">No supporting evidence.</p>
      )}
      {rulesOut.length > 0 && (
        <>
          <h3 className="label-caps">Evidence used to rule things out</h3>
          {list(rulesOut)}
        </>
      )}
      {gaps.length > 0 && (
        <>
          <h3 className="label-caps">Looked for, not found</h3>
          {list(gaps)}
        </>
      )}
    </Section>
  );
}

export function RuledOutList({ a }: { a: Attribution }) {
  return (
    <Section title="Ruled out">
      {a.ruled_out.length === 0 ? (
        <p className="text-sm text-slate-700">Nothing ruled out.</p>
      ) : (
        <ul className="flex flex-col gap-2 text-sm">
          {a.ruled_out.map((r) => (
            <li
              key={r.candidate}
              className="rounded-md border border-slate-300 p-3"
            >
              <p className="font-semibold text-slate-900">{r.candidate}</p>
              <p className="text-slate-800">{r.reason}</p>
              {r.evidence_refs.length > 0 && (
                <p className="mt-1 flex flex-wrap gap-2">
                  {r.evidence_refs.map((ref) => (
                    <Link
                      key={ref}
                      href={evidenceHref(a.run_id, ref)}
                      className="font-mono text-emerald-800 hover:underline"
                    >
                      {ref}
                    </Link>
                  ))}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

/** UNATTRIBUTED / NEEDS_REVIEW: say plainly what evidence is missing instead of guessing (P, ET-27). */
export function MissingEvidence({ a }: { a: Attribution }) {
  if (a.missing.length === 0 && a.decision === "ATTRIBUTED") return null;
  return (
    <section
      aria-label="Missing evidence"
      className="rounded-md border border-amber-600 bg-amber-50 p-4 text-sm text-amber-950"
    >
      <h2 className="mb-2 font-semibold">
        {a.decision === "UNATTRIBUTED"
          ? "Not attributed — the evidence is not enough to name a cause"
          : a.decision === "NEEDS_REVIEW"
            ? "Needs review — correlated, not proven"
            : "Some evidence is missing"}
      </h2>
      {a.missing.length > 0 ? (
        <ul className="list-disc pl-5">
          {a.missing.map((m) => (
            <li key={m}>{m}</li>
          ))}
        </ul>
      ) : (
        <p>{a.reason}</p>
      )}
    </section>
  );
}

export function Narrative({ a }: { a: Attribution }) {
  return (
    <Section title="Explanation">
      <p className="text-slate-900">{a.narrative || "No narrative yet."}</p>
      {a.unresolved.length > 0 && (
        <>
          <h3 className="label-caps">Still unknown</h3>
          <ul className="list-disc pl-5 text-sm text-slate-900">
            {a.unresolved.map((u) => (
              <li key={u}>{u}</li>
            ))}
          </ul>
        </>
      )}
    </Section>
  );
}

type Mode = "none" | "confirm" | "correct" | "decline";

export function DecisionPanel({
  incidentId,
  a,
}: {
  incidentId: string;
  a: Attribution;
}) {
  const { role } = useRole();
  const { showError } = useToast();
  const decide = useDecideAttribution(incidentId);
  const allowed = can(role, "confirm_attribution");
  const [mode, setMode] = useState<Mode>("none");
  const [note, setNote] = useState("");
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState("");
  const [form, setForm] = useState<CorrectionForm>(() => correctionFrom(a));
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const submit = () => {
    const built =
      mode === "confirm"
        ? buildConfirm(note)
        : mode === "correct"
          ? buildCorrection(form, a)
          : buildDecline(reason, missing);
    if ("error" in built) {
      setError(built.error);
      return;
    }
    setError(null);
    decide.mutate(built.body, {
      onSuccess: () => {
        setDone(`Recorded: ${built.body.decision}`);
        setMode("none");
      },
      onError: showError,
    });
  };

  const setChange = (
    i: number,
    key: "field" | "previous" | "current",
    value: string,
  ) =>
    setForm((f) => ({
      ...f,
      changes: f.changes.map((c, n) => (n === i ? { ...c, [key]: value } : c)),
    }));

  const btn =
    "rounded-md border px-4 py-2 text-sm font-medium transition-colors disabled:cursor-not-allowed";
  return (
    <Section title="Your decision">
      <p className="text-sm text-slate-700">
        The cause is a proposal until a person confirms, corrects or declines
        it. A correction is recorded and reused in later decisions.
      </p>
      <div className="flex flex-wrap gap-2">
        {(["confirm", "correct", "decline"] as const).map((m) => (
          <button
            key={m}
            type="button"
            disabled={!allowed || decide.isPending}
            title={allowed ? undefined : whoCan("confirm_attribution")}
            onClick={() => {
              setMode(m);
              setError(null);
              setDone(null);
            }}
            className={`${btn} ${mode === m ? "border-emerald-700 bg-emerald-50 text-emerald-900" : "border-slate-400 hover:bg-slate-100"}`}
          >
            {m === "confirm"
              ? "Confirm"
              : m === "correct"
                ? "Correct"
                : "Decline"}
          </button>
        ))}
      </div>
      {!allowed && (
        <p className="text-sm text-slate-700">
          {whoCan("confirm_attribution")}
        </p>
      )}
      {done && (
        <p role="status" className="text-sm font-semibold text-emerald-800">
          {done}
        </p>
      )}

      {mode === "confirm" && (
        <label className="flex flex-col gap-1 text-sm">
          <span className="label-caps">Note (optional)</span>
          <input value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
      )}

      {mode === "correct" && (
        <div className="flex flex-col gap-3">
          <label className="flex flex-col gap-1 text-sm">
            <span className="label-caps">Object name</span>
            <input
              aria-label="Object name"
              value={form.objectName}
              onChange={(e) => setForm({ ...form, objectName: e.target.value })}
            />
          </label>
          {form.changes.map((c, i) => (
            <div key={i} className="grid grid-cols-3 gap-2">
              <input
                aria-label={`Field ${i + 1}`}
                placeholder="field"
                value={c.field}
                onChange={(e) => setChange(i, "field", e.target.value)}
              />
              <input
                aria-label={`Old value ${i + 1}`}
                placeholder="old"
                value={c.previous}
                onChange={(e) => setChange(i, "previous", e.target.value)}
              />
              <input
                aria-label={`New value ${i + 1}`}
                placeholder="new"
                value={c.current}
                onChange={(e) => setChange(i, "current", e.target.value)}
              />
            </div>
          ))}
          <button
            type="button"
            className={`${btn} self-start border-slate-400 hover:bg-slate-100`}
            onClick={() =>
              setForm({
                ...form,
                changes: [
                  ...form.changes,
                  { field: "", previous: "", current: "" },
                ],
              })
            }
          >
            Add field
          </button>
          <label className="flex flex-col gap-1 text-sm">
            <span className="label-caps">Rationale</span>
            <textarea
              aria-label="Rationale"
              value={form.rationale}
              onChange={(e) => setForm({ ...form, rationale: e.target.value })}
            />
          </label>
        </div>
      )}

      {mode === "decline" && (
        <div className="flex flex-col gap-3">
          <label className="flex flex-col gap-1 text-sm">
            <span className="label-caps">Reason</span>
            <textarea
              aria-label="Reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span className="label-caps">
              Missing evidence (comma or new line separated)
            </span>
            <textarea
              aria-label="Missing evidence"
              value={missing}
              onChange={(e) => setMissing(e.target.value)}
            />
          </label>
        </div>
      )}

      {error && (
        <p role="alert" className="text-sm text-red-800">
          {error}
        </p>
      )}
      {mode !== "none" && (
        <button
          type="button"
          onClick={submit}
          disabled={decide.isPending}
          className="btn-primary self-start"
        >
          {decide.isPending ? "Sending…" : `Send ${mode}`}
        </button>
      )}
    </Section>
  );
}

export function CauseTab({
  incidentId,
  status,
}: {
  incidentId: string;
  status: string;
}) {
  const q = useIncidentAttribution(incidentId);
  if (q.isPending)
    return <p className="text-sm text-slate-700">Loading cause…</p>;
  if (!q.data) {
    if (q.error instanceof ApiError && q.error.status === 404)
      return (
        <p className="card text-sm text-slate-800">
          No cause has been proposed yet — the incident is {status}. Attribution
          runs after detection; this tab fills in when it does.
        </p>
      );
    return (
      <p role="alert" className="text-sm text-red-800">
        Could not load the cause: {describeError(q.error).message}
      </p>
    );
  }
  const a = q.data;
  return (
    <div className="flex flex-col gap-4">
      <MissingEvidence a={a} />
      <CauseSummary a={a} />
      <ChangeDetails runId={a.run_id} a={a} />
      <Narrative a={a} />
      <EvidenceList a={a} />
      <RuledOutList a={a} />
      <DecisionPanel key={a.id ?? "none"} incidentId={incidentId} a={a} />
    </div>
  );
}
