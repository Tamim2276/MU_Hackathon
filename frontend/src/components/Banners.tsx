/** Degraded-mode banners (BUILD_PLAN 4.18). Fed from /system/status from A7/A8 on. */
export type PlatformFlags = {
  aiDegraded?: boolean;
  telemetryBackup?: boolean;
  readOnly?: boolean;
  /** NEXT_PUBLIC_API_MOCK=1: data on screen is sample data, never real (BUILD_PLAN 10.1). */
  mockData?: boolean;
};

export function Banners({
  aiDegraded,
  telemetryBackup,
  readOnly,
  mockData,
}: PlatformFlags) {
  if (!aiDegraded && !telemetryBackup && !readOnly && !mockData) return null;
  return (
    <div className="flex flex-col">
      {readOnly && (
        <div
          role="alert"
          className="bg-red-700 px-4 py-2 text-sm font-semibold text-white"
        >
          READ-ONLY — analysis only, remediation disabled (audit store
          unreachable)
        </div>
      )}
      {telemetryBackup && (
        <div
          role="status"
          className="bg-amber-500 px-4 py-2 text-sm text-slate-900"
        >
          Telemetry: backup path in use
        </div>
      )}
      {mockData && (
        <div
          role="status"
          className="bg-violet-700 px-4 py-2 text-sm font-semibold text-white"
        >
          MOCK DATA — sample responses from BUILD_PLAN 6.5, not the live
          platform
        </div>
      )}
      {aiDegraded && (
        <div
          role="status"
          className="bg-amber-200 px-4 py-2 text-sm text-slate-900"
        >
          AI degraded — fallback model or rules answering; check each
          decision&apos;s source
        </div>
      )}
    </div>
  );
}
