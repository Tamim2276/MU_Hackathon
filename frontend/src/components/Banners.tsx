/** Degraded-mode banners (BUILD_PLAN 4.18). Fed from /system/status from A7/A8 on. */
export type PlatformFlags = {
  aiDegraded?: boolean;
  telemetryBackup?: boolean;
  readOnly?: boolean;
};

export function Banners({
  aiDegraded,
  telemetryBackup,
  readOnly,
}: PlatformFlags) {
  if (!aiDegraded && !telemetryBackup && !readOnly) return null;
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
