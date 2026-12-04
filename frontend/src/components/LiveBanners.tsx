"use client";

import { Banners } from "@/components/Banners";
import { useReadOnly } from "@/lib/readOnly";

/** Banners with live flags: READ-ONLY turns on as soon as the API answers 503 READ_ONLY_MODE. */
export function LiveBanners({ mockData }: { mockData: boolean }) {
  const readOnly = useReadOnly();
  return <Banners mockData={mockData} readOnly={readOnly} />;
}
