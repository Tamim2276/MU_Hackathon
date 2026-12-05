"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { describeError } from "@/components/Toast";
import { useIncidents, useRuns } from "@/api/hooks";
import {
  INCIDENT_STATUSES,
  SEVERITIES,
  type IncidentFilters,
  type IncidentSummary,
  type Run,
} from "@/api/types";
import { StatusBadge } from "@/components/StatusBadge";
import {
  NO_FILTERS,
  distinct,
  incidentsPath,
  severityTone,
  statusTone,
} from "@/lib/incidents";
import { ageFrom, toBstDateTime } from "@/lib/time";

/**
 * Age on the scenario clock of the incident's run: replays happen in fixture time, so a wall-clock age
 * ("2 d ago") would be wrong. Without a known run clock the age is shown as "—".
 */
export function incidentAge(incident: IncidentSummary, runs: Run[]): string {
  const clock = runs.find((r) => r.id === incident.run_id)?.clock_at;
  if (!clock) return "—";
  return ageFrom(incident.opened_at, new Date(clock));
}

function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: readonly string[];
  onChange: (value: string) => void;
}) {
  return (
    <label className="flex flex-col gap-1 text-sm">
      <span className="label-caps">{label}</span>
      <select
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="min-w-40"
      >
        <option value="">All</option>
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    </label>
  );
}

export function IncidentTable({
  incidents,
  runs,
}: {
  incidents: IncidentSummary[];
  runs: Run[];
}) {
  if (incidents.length === 0)
    return (
      <p className="text-sm text-slate-600">
        No incidents match. An incident opens by itself when users start failing
        — go to{" "}
        <Link className="text-emerald-700 underline" href="/try">
          Try it
        </Link>{" "}
        and run a sample to create one.
      </p>
    );
  return (
    <table className="w-full text-sm">
      <thead className="label-caps text-left">
        <tr>
          <th className="py-2">Incident</th>
          <th>Severity</th>
          <th>Status</th>
          <th>Service</th>
          <th>Run</th>
          <th>Summary</th>
          <th>Opened</th>
          <th title="Measured on the run's scenario clock">Age</th>
        </tr>
      </thead>
      <tbody>
        {incidents.map((inc) => (
          <tr key={inc.id} className="row-hover border-t border-slate-200">
            <td className="py-2 font-mono">
              <Link
                href={`/incidents/${encodeURIComponent(inc.id)}`}
                className="font-semibold text-emerald-800 underline-offset-2 hover:underline"
              >
                {inc.id}
              </Link>
            </td>
            <td>
              <StatusBadge tone={severityTone(inc.severity)}>
                {inc.severity ?? "no severity"}
              </StatusBadge>
            </td>
            <td>
              <StatusBadge tone={statusTone(inc.status)}>
                {inc.status}
              </StatusBadge>
            </td>
            <td>{inc.service}</td>
            <td className="font-mono">{inc.run_id}</td>
            <td className="max-w-md">{inc.summary}</td>
            <td className="whitespace-nowrap">
              {toBstDateTime(inc.opened_at)}
            </td>
            <td className="whitespace-nowrap">{incidentAge(inc, runs)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Filters given in the URL (?severity=SEV-1 from the dashboard links), so links land pre-filtered. */
export function filtersFromQuery(
  params: URLSearchParams | null,
): IncidentFilters {
  return {
    status: params?.get("status") ?? "",
    severity: params?.get("severity") ?? "",
    service: params?.get("service") ?? "",
    run_id: params?.get("run_id") ?? "",
  };
}

export function IncidentList() {
  const params = useSearchParams();
  const [filters, setFilters] = useState<IncidentFilters>(() =>
    filtersFromQuery(params),
  );
  const filtered = useIncidents(incidentsPath(filters));
  const all = useIncidents("/incidents"); // options for the service / run dropdowns
  const runs = useRuns();

  const set = (key: keyof IncidentFilters) => (value: string) =>
    setFilters((f) => ({ ...f, [key]: value }));
  const everything = all.data ?? [];
  const active = Object.values(filters).some(Boolean);

  return (
    <section className="flex flex-col gap-4">
      <div className="flex items-baseline justify-between">
        <h1 className="text-2xl font-semibold text-slate-900">Incidents</h1>
        <p className="muted text-sm">Times in BST · refreshes every 5 s</p>
      </div>

      <div className="card flex flex-wrap items-end gap-4">
        <FilterSelect
          label="Status"
          value={filters.status}
          options={INCIDENT_STATUSES}
          onChange={set("status")}
        />
        <FilterSelect
          label="Severity"
          value={filters.severity}
          options={SEVERITIES}
          onChange={set("severity")}
        />
        <FilterSelect
          label="Service"
          value={filters.service}
          options={distinct(everything, (i) => i.service)}
          onChange={set("service")}
        />
        <FilterSelect
          label="Run"
          value={filters.run_id}
          options={distinct(everything, (i) => i.run_id)}
          onChange={set("run_id")}
        />
        {active && (
          <button
            type="button"
            onClick={() => setFilters(NO_FILTERS)}
            className="rounded-md border border-slate-400 px-3 py-2 text-sm hover:bg-slate-100"
          >
            Clear filters
          </button>
        )}
      </div>

      <div className="card">
        {filtered.isPending ? (
          <p className="text-sm text-slate-600">Loading incidents…</p>
        ) : filtered.isError && !filtered.data ? (
          <p role="alert" className="text-sm text-red-800">
            Could not load incidents: {describeError(filtered.error).message}
          </p>
        ) : (
          <IncidentTable
            incidents={filtered.data ?? []}
            runs={runs.data ?? []}
          />
        )}
      </div>
    </section>
  );
}
