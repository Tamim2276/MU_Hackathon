import { Suspense } from "react";

import { IncidentDetailFromRoute } from "@/components/incidents/IncidentDetailView";

/** The id comes from the URL at request time, so the page body renders inside Suspense (Next.js 16). */
export default function IncidentDetailPage() {
  return (
    <main className="p-6">
      <Suspense
        fallback={<p className="text-sm text-slate-700">Loading incident…</p>}
      >
        <IncidentDetailFromRoute />
      </Suspense>
    </main>
  );
}
