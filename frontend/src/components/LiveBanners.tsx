"use client";

import { useSystemStatus } from "@/api/hooks";
import { onBackupPath, useTelemetryStatus } from "@/api/telemetry";
import { Banners } from "@/components/Banners";
import { useReadOnly } from "@/lib/readOnly";

/**
 * Banners with live flags. READ-ONLY turns on when /system/status says so (audit store not writable)
 * or as soon as any call answers 503 READ_ONLY_MODE. The telemetry banner turns on when the live
 * telemetry path failed over to the fixture store (/telemetry/status).
 */
export function LiveBanners({ mockData }: { mockData: boolean }) {
  const seen = useReadOnly();
  const status = useSystemStatus();
  const telemetry = useTelemetryStatus();
  return (
    <Banners
      mockData={mockData}
      readOnly={seen || status.data?.read_only === true}
      telemetryBackup={onBackupPath(telemetry.data)}
    />
  );
}
