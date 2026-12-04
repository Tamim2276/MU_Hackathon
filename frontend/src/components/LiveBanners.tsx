"use client";

import { useSystemStatus } from "@/api/hooks";
import { Banners } from "@/components/Banners";
import { useReadOnly } from "@/lib/readOnly";

/**
 * Banners with live flags. READ-ONLY turns on when /system/status says so (audit store not writable)
 * or as soon as any call answers 503 READ_ONLY_MODE.
 */
export function LiveBanners({ mockData }: { mockData: boolean }) {
  const seen = useReadOnly();
  const status = useSystemStatus();
  return (
    <Banners
      mockData={mockData}
      readOnly={seen || status.data?.read_only === true}
    />
  );
}
