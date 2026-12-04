import type { IncidentDetail, Run } from "@/api/types";
import { StatusBadge, type Tone } from "@/components/StatusBadge";
import { severityTone, statusTone } from "@/lib/incidents";
import { toBstDateTime } from "@/lib/time";

const AI_TONE: Record<string, Tone> = {
  ok: "ok",
  degraded: "warn",
  unavailable: "bad",
};

/** Who answered the AI steps: the model, and the model it fell back from (Gemini → Qwen → rules). */
export function modelText(p: IncidentDetail["processing"]): string {
  if (!p.answered_by) return "no AI step recorded yet";
  return p.fallback_from
    ? `${p.answered_by} (fallback from ${p.fallback_from})`
    : p.answered_by;
}

function Fact({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="label-caps">{label}</dt>
      <dd className="text-sm text-slate-900">{children}</dd>
    </div>
  );
}

export function IncidentHeader({
  incident,
  run,
}: {
  incident: IncidentDetail;
  run: Run | undefined;
}) {
  const ai = incident.processing.ai_status;
  return (
    <header className="card flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-mono text-2xl font-semibold text-slate-900">
          {incident.id}
        </h1>
        <StatusBadge tone={statusTone(incident.status)}>
          {incident.status}
        </StatusBadge>
        <StatusBadge tone={severityTone(incident.severity)}>
          {incident.severity ?? "no severity yet"}
        </StatusBadge>
      </div>
      <p className="text-slate-800">{incident.summary}</p>
      {incident.severity_reason && (
        <p className="text-sm text-slate-700">
          <span className="font-semibold">Severity reason: </span>
          {incident.severity_reason}
        </p>
      )}
      <dl className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Fact label="Service">{incident.service}</Fact>
        <Fact label="Run">
          <span className="font-mono">{incident.run_id}</span>
          {run && (
            <span className="text-slate-700">
              {" "}
              · scenario {run.scenario} · {run.reading} reading
            </span>
          )}
        </Fact>
        <Fact label="Autonomy">
          {incident.autonomy_level ?? "default (config/agent.yaml)"}
        </Fact>
        <Fact label="AI status">
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge tone={ai ? (AI_TONE[ai] ?? "unknown") : "unknown"}>
              {ai ?? "unknown"}
            </StatusBadge>
            <span>{modelText(incident.processing)}</span>
          </span>
        </Fact>
        <Fact label="Processing">{incident.processing.state ?? "—"}</Fact>
        <Fact label="Opened">{toBstDateTime(incident.opened_at)}</Fact>
        <Fact label="Updated">{toBstDateTime(incident.updated_at)}</Fact>
        <Fact label="Reopened">{incident.reopen_count} ×</Fact>
      </dl>
      {incident.escalation_reasons.length > 0 && (
        <div
          role="status"
          className="rounded-md border border-red-700 bg-red-50 p-3 text-sm text-red-900"
        >
          <span className="font-semibold">Escalated: </span>
          {incident.escalation_reasons.join(" · ")}
        </div>
      )}
    </header>
  );
}
