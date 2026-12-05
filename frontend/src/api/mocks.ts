import alerts from "@/mocks/alerts.json";
import dashboardSummary from "@/mocks/dashboard-summary.json";
import executions from "@/mocks/executions.json";
import evidenceIncident from "@/mocks/evidence-incident.json";
import evidenceItem from "@/mocks/evidence-item.json";
import history from "@/mocks/history.json";
import incident from "@/mocks/incident.json";
import incidents from "@/mocks/incidents.json";
import indicators from "@/mocks/indicators.json";
import runs from "@/mocks/runs.json";
import scenarios from "@/mocks/scenarios.json";
import slo from "@/mocks/slo.json";
import systemStatus from "@/mocks/system-status.json";
import plans from "@/mocks/plans.json";
import trajectory from "@/mocks/trajectory.json";

/** Path patterns (query string ignored) → mock body. Unknown paths answer 404 like the real API. */
const ROUTES: [RegExp, unknown][] = [
  [/^\/system\/status$/, systemStatus],
  [/^\/dashboard\/summary$/, dashboardSummary],
  [/^\/indicators$/, indicators],
  [/^\/incidents$/, incidents],
  [/^\/incidents\/[^/]+$/, incident],
  [/^\/incidents\/[^/]+\/plans$/, plans],
  [/^\/incidents\/[^/]+\/executions$/, executions],
  [/^\/history\/[^/]+$/, history],
  [/^\/alerts$/, alerts],
  [/^\/evidence$/, evidenceIncident],
  [/^\/evidence\/[^/]+\/[^/]+$/, evidenceItem],
  [/^\/agent\/runs\/[^/]+\/trajectory$/, trajectory],
  [/^\/scenarios(\?.*)?$/, scenarios],
  [/^\/runs$/, runs],
  [/^\/slo$/, slo],
];

export function findMock(path: string): unknown | undefined {
  const bare = path.split("?")[0];
  return ROUTES.find(([pattern]) => pattern.test(bare))?.[1];
}
