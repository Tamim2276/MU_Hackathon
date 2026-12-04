import { Suspense } from "react";

import { EvidenceFromRoute } from "@/components/evidence/EvidenceViewer";

export default function EvidenceViewerPage() {
  return (
    <main className="p-6">
      <Suspense
        fallback={<p className="text-sm text-slate-700">Loading evidence…</p>}
      >
        <EvidenceFromRoute />
      </Suspense>
    </main>
  );
}
