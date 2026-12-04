import { Suspense } from "react";

import { IncidentList } from "@/components/incidents/IncidentList";

/** Filters can come from the URL (?severity=…), so the list renders inside Suspense (Next.js 16). */
export default function IncidentsPage() {
  return (
    <main className="p-6">
      <Suspense
        fallback={<p className="text-sm text-slate-700">Loading incidents…</p>}
      >
        <IncidentList />
      </Suspense>
    </main>
  );
}
