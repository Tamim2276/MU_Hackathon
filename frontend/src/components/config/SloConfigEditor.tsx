"use client";

import { useState } from "react";

import { apiFetch } from "@/api/client";
import { useApiGet, useRuns } from "@/api/hooks";
import type { Assumption, IndicatorSnapshot, SloConfigView } from "@/api/types";
import { useRole } from "@/components/RoleProvider";
import { useToast } from "@/components/Toast";
import { can, whoCan } from "@/lib/permissions";
import { buildPatch, formFrom, type SloForm } from "@/lib/sloForm";

import { BeforeAfter } from "./BeforeAfter";

const SERVICE = "payments-api";
const ASSUMPTIONS: { value: Assumption; label: string }[] = [
  {
    value: "sustained",
    label: "sustained — rate held over the long window (Appendix C)",
  },
  {
    value: "clean_prior",
    label: "clean prior — time before the fixture was error-free (§17 item 5)",
  },
  {
    value: "require_data",
    label: "require data — report the tier as insufficient data",
  },
];

function Editor({ config }: { config: SloConfigView }) {
  const { role } = useRole();
  const { showError } = useToast();
  const runs = useRuns();
  const [form, setForm] = useState<SloForm>(() => formFrom(config, SERVICE));
  const [runId, setRunId] = useState("");
  const [errors, setErrors] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{
    before: IndicatorSnapshot;
    after: IndicatorSnapshot;
  } | null>(null);
  const allowed = can(role, "change_slo_config");
  const set = (patch: Partial<SloForm>) => setForm((f) => ({ ...f, ...patch }));

  const save = async () => {
    const { patch, errors: problems } = buildPatch(form, config, SERVICE);
    setErrors(problems);
    if (!patch) return;
    setBusy(true);
    try {
      const q = `?run_id=${encodeURIComponent(runId)}&service=${SERVICE}`;
      const before = runId
        ? await apiFetch<IndicatorSnapshot>(`/indicators${q}`, { role })
        : null;
      await apiFetch(`/slo/${SERVICE}`, { role, method: "PATCH", body: patch });
      if (before) {
        const after = await apiFetch<IndicatorSnapshot>(
          "/indicators/recompute",
          {
            role,
            method: "POST",
            body: { run_id: runId, service: SERVICE },
          },
        );
        setResult({ before, after });
      }
    } catch (err) {
      showError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-baseline justify-between">
        <h1 className="text-2xl font-semibold">SLO configuration</h1>
        <span className="text-xs text-slate-500">
          config version {config.config_version}
        </span>
      </div>
      {!allowed && (
        <p className="text-sm text-amber-700">
          Read-only for you. {whoCan("change_slo_config")}
        </p>
      )}

      <fieldset
        disabled={!allowed || busy}
        className="grid gap-4 rounded border bg-white p-4 md:grid-cols-2"
      >
        <legend className="px-1 text-sm font-semibold">{SERVICE}</legend>
        <label className="flex flex-col text-sm">
          Objective (%)
          <input
            aria-label="Objective (%)"
            className="rounded border px-2 py-1"
            inputMode="decimal"
            value={form.objectivePct}
            onChange={(e) => set({ objectivePct: e.target.value })}
          />
        </label>
        <label className="flex flex-col text-sm">
          Window (days)
          <input
            aria-label="Window (days)"
            className="rounded border px-2 py-1"
            inputMode="numeric"
            value={form.windowDays}
            onChange={(e) => set({ windowDays: e.target.value })}
          />
        </label>
        <label className="flex flex-col text-sm md:col-span-2">
          Long-window assumption (5-minute fixtures)
          <select
            aria-label="Long-window assumption"
            className="rounded border px-2 py-1"
            value={form.assumption}
            onChange={(e) => {
              const v = ASSUMPTIONS.find((a) => a.value === e.target.value);
              if (v) set({ assumption: v.value });
            }}
          >
            {ASSUMPTIONS.map((a) => (
              <option key={a.value} value={a.value}>
                {a.label}
              </option>
            ))}
          </select>
        </label>
        <div className="text-sm md:col-span-2">
          <div className="mb-1">Exclusion rules</div>
          {config.exclusions.map((rule) => (
            <label
              key={rule.id}
              className="mr-4 inline-flex items-center gap-1"
            >
              <input
                type="checkbox"
                checked={form.exclusions[rule.id] ?? false}
                onChange={(e) =>
                  set({
                    exclusions: {
                      ...form.exclusions,
                      [rule.id]: e.target.checked,
                    },
                  })
                }
              />
              <span className="font-mono">{rule.id}</span>
            </label>
          ))}
        </div>
        <label className="flex flex-col text-sm">
          Recompute on stored data of run
          <select
            aria-label="Run to recompute"
            className="rounded border px-2 py-1"
            value={runId}
            onChange={(e) => setRunId(e.target.value)}
          >
            <option value="">— no recompute —</option>
            {(runs.data ?? []).map((r) => (
              <option key={r.id} value={r.id}>
                {r.id} · {r.scenario} ({r.reading})
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col text-sm">
          Reason (stored with the new version)
          <input
            aria-label="Reason"
            className="rounded border px-2 py-1"
            value={form.reason}
            onChange={(e) => set({ reason: e.target.value })}
          />
        </label>
        <div className="md:col-span-2">
          <button
            type="button"
            onClick={save}
            className="rounded bg-emerald-600 px-4 py-2 text-white disabled:bg-slate-300"
          >
            {busy ? "Saving…" : "Save and recompute"}
          </button>
        </div>
      </fieldset>

      {errors.length > 0 && (
        <ul
          role="alert"
          className="list-disc rounded border border-red-300 bg-red-50 p-3 pl-6 text-sm"
        >
          {errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}

      {result && (
        <section
          aria-label="Recompute result"
          className="rounded border bg-white p-4"
        >
          <BeforeAfter before={result.before} after={result.after} />
        </section>
      )}

      <section
        aria-label="Burn-rate ladder"
        className="rounded border bg-white p-4"
      >
        <h2 className="mb-2 text-sm font-semibold text-slate-600 uppercase">
          Burn-rate ladder (both windows must burn)
        </h2>
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-slate-500 uppercase">
            <tr>
              <th>Tier</th>
              <th>Long</th>
              <th>Short</th>
              <th>Factor</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {config.burn_rate_ladder.map((t) => (
              <tr key={t.tier} className="border-t border-slate-100">
                <td className="py-1">{t.tier}</td>
                <td>{t.long}</td>
                <td>{t.short}</td>
                <td>{t.factor}×</td>
                <td>{t.action}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

export function SloConfigEditor() {
  const config = useApiGet<SloConfigView>("/slo");
  if (config.isPending)
    return <p className="text-slate-500">Loading configuration…</p>;
  if (config.error)
    return (
      <p role="alert">
        Could not load the SLO configuration: {config.error.message}
      </p>
    );
  // key: a new config version resets the form to the stored values
  return <Editor key={config.data.config_version} config={config.data} />;
}
