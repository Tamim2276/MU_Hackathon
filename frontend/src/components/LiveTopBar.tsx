"use client";

import { useSystemStatus } from "@/api/hooks";
import { TopBar } from "@/components/TopBar";

/** Top bar with the answering instance and version from GET /system/status (refreshes every 5 s). */
export function LiveTopBar() {
  const status = useSystemStatus();
  return (
    <TopBar
      instance={status.data?.instance_id}
      version={status.data?.app_version}
    />
  );
}
