/**
 * Datasets (final plan, contract C2; backend by Yeaser): where scenarios come from.
 *   GET /datasets · POST /datasets/generate {seed} · POST /datasets/upload (multipart file)
 *   DELETE /datasets/{id} · GET /scenarios?dataset= · POST /runs {..., dataset}
 *   POST /datasets/custom (contract C3, optional)
 * Until the backend has them, GET /datasets answers 404 and the UI shows the bundled data only.
 * In mock mode (NEXT_PUBLIC_API_MOCK=1) everything is answered here, in memory.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, apiFetch, roleHeaders } from "@/api/client";
import { apiBase, isMockMode } from "@/api/config";
import { useRole } from "@/components/RoleProvider";
import problemsMock from "@/mocks/custom-problems.json";
import datasetsMock from "@/mocks/datasets.json";

export type Dataset = {
  id: string; // bundled | seed-<n> | upload-<id> | custom-<id>
  label: string;
  source: "bundled" | "generated" | "uploaded" | "custom" | string;
  seed: number | null;
  created_at: string | null;
  scenarios: number;
};

export type FieldProblem = { field: string; problem: string };

/** 422 from upload / generate / custom: one problem per field, shown next to the form. */
export class DatasetError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly errors: FieldProblem[],
  ) {
    super(message);
    this.name = "DatasetError";
  }
}

export const BUNDLED: Dataset = {
  id: "bundled",
  label: "Organiser data",
  source: "bundled",
  seed: null,
  created_at: null,
  scenarios: 0,
};

export type DatasetList = { served: boolean; items: Dataset[] };

/** One problem the custom-incident form may ask for (GET /datasets/custom/problems). */
export type CustomProblem = {
  id: string;
  field: string | null;
  object_kinds: string[];
  direction: string;
  explains: string;
};

/**
 * The services a custom incident can hurt (upstreams of the bundled topology). The server is the judge:
 * when it answers "not an upstream service; one of …", the form takes its list instead (upstreamsFrom).
 */
export const UPSTREAMS = [
  "fx-rates-cache",
  "fx-rates-service",
  "kyc-service",
  "ledger-service",
  "notification-service",
  "settlement-service",
];

export function upstreamsFrom(problem: string): string[] | null {
  const m = /one of (.+)$/.exec(problem);
  return m ? m[1].split(/,\s*/).filter(Boolean) : null;
}

/** FastAPI validation errors come back as one message "Field 'x' is invalid: why"; turn it into a field error. */
export function fieldFromMessage(message: string | undefined): FieldProblem[] {
  const m = /Field '([^']+)' is invalid: (.+)$/.exec(message ?? "");
  return m ? [{ field: m[1], problem: m[2] }] : [];
}

export function isValidSeed(text: string): boolean {
  return /^\d{1,9}$/.test(text.trim());
}

// ---------- mock store (mock mode only) ----------
let mockItems: Dataset[] | null = null;
function mockList(): Dataset[] {
  if (mockItems === null)
    mockItems = structuredClone(datasetsMock) as Dataset[];
  return mockItems;
}
/** Tests reset the in-memory mock store between cases. */
export function resetDatasetMocks(): void {
  mockItems = null;
}
function mockAdd(d: Dataset): Dataset {
  mockItems = [...mockList().filter((x) => x.id !== d.id), d];
  return d;
}

/** Checks done in the browser before upload (the server checks again, with the official format). */
export function checkFixtureText(text: string): FieldProblem[] {
  let doc: unknown;
  try {
    doc = JSON.parse(text);
  } catch {
    return [{ field: "file", problem: "is not valid JSON" }];
  }
  if (typeof doc !== "object" || doc === null || Array.isArray(doc))
    return [
      { field: "file", problem: "must be one JSON object (one fixture)" },
    ];
  const d = doc as Record<string, unknown>;
  const out: FieldProblem[] = [];
  const win = d.window as Record<string, unknown> | undefined;
  if (!win || typeof win !== "object")
    out.push({ field: "window", problem: "missing" });
  else {
    if (!win.start) out.push({ field: "window.start", problem: "missing" });
    if (!win.end) out.push({ field: "window.end", problem: "missing" });
  }
  return out;
}

// ---------- reads ----------
export function useDatasets() {
  const { role } = useRole();
  return useQuery({
    queryKey: ["/datasets", role],
    queryFn: async (): Promise<DatasetList> => {
      if (isMockMode())
        return { served: true, items: structuredClone(mockList()) };
      try {
        const items = await apiFetch<Dataset[]>("/datasets", { role });
        return { served: true, items: items.length ? items : [BUNDLED] };
      } catch (err) {
        if (
          err instanceof ApiError &&
          (err.status === 404 || err.status === 405)
        )
          return { served: false, items: [BUNDLED] };
        throw err;
      }
    },
  });
}

// ---------- writes ----------
async function send<T>(
  path: string,
  init: RequestInit & { role: Parameters<typeof roleHeaders>[0] },
): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${apiBase()}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...roleHeaders(init.role),
        ...(init.headers ?? {}),
      },
    });
  } catch (err) {
    throw new DatasetError(
      0,
      `The platform API is unreachable (${String(err)})`,
      [],
    );
  }
  if (res.status === 204) return undefined as T;
  const body: unknown = await res.json().catch(() => null);
  if (res.ok) return body as T;
  const b = (body ?? {}) as {
    errors?: FieldProblem[];
    message?: string;
    detail?: string;
  };
  const message =
    res.status === 404 || res.status === 405
      ? "New data is not available on this server yet (the datasets API lands with Yeaser's track)."
      : b.message || b.detail || `Request failed (HTTP ${res.status})`;
  throw new DatasetError(
    res.status,
    message,
    Array.isArray(b.errors) ? b.errors : [],
  );
}

function useDatasetMutation<V, R>(
  run: (v: V, role: Parameters<typeof roleHeaders>[0]) => Promise<R>,
) {
  const { role } = useRole();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (v: V) => run(v, role),
    onSuccess: () => client.invalidateQueries(),
  });
}

export function useGenerateDataset() {
  return useDatasetMutation<number, Dataset>(async (seed, role) => {
    if (isMockMode())
      return mockAdd({
        id: `seed-${seed}`,
        label: `Generated from seed ${seed}`,
        source: "generated",
        seed,
        created_at: new Date().toISOString(),
        scenarios: 35,
      });
    return send<Dataset>("/datasets/generate", {
      role,
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ seed }),
    });
  });
}

export function useUploadDataset() {
  return useDatasetMutation<File, Dataset>(async (file, role) => {
    if (isMockMode()) {
      const problems = checkFixtureText(await file.text());
      if (problems.length)
        throw new DatasetError(
          422,
          "The file is not in the official fixture format.",
          problems,
        );
      return mockAdd({
        id: `upload-${Date.now().toString(36)}`,
        label: `Uploaded: ${file.name}`,
        source: "uploaded",
        seed: null,
        created_at: new Date().toISOString(),
        scenarios: 1,
      });
    }
    const form = new FormData();
    form.append("file", file);
    return send<Dataset>("/datasets/upload", {
      role,
      method: "POST",
      body: form,
    });
  });
}

export function useDeleteDataset() {
  return useDatasetMutation<string, void>(async (id, role) => {
    if (isMockMode()) {
      mockItems = mockList().filter((d) => d.id !== id);
      return;
    }
    await send<void>(`/datasets/${encodeURIComponent(id)}`, {
      role,
      method: "DELETE",
    });
  });
}

/** Contract C3: a small incident described in a form; `problem: "other"` must end in NEEDS_REVIEW. */
export type CustomIncident = {
  name: string;
  service: string;
  problem: string;
  error_percent: number;
  starts_after_seconds: number;
  requests_per_second: number;
  change: {
    object_kind: string;
    object_name: string;
    field: string;
    previous_value: string;
    current_value: string;
    author: string;
    message: string;
  };
};

export function useCustomProblems() {
  const { role } = useRole();
  return useQuery({
    queryKey: ["/datasets/custom/problems", role],
    staleTime: Infinity,
    queryFn: async () =>
      isMockMode()
        ? (structuredClone(problemsMock) as CustomProblem[])
        : apiFetch<CustomProblem[]>("/datasets/custom/problems", { role }),
  });
}

/** First scenario of a dataset (an upload or a custom incident holds exactly one). */
export async function firstScenario(
  dataset: string,
  role: Parameters<typeof roleHeaders>[0],
): Promise<{ scenario: string; reading: string } | null> {
  const rows = await apiFetch<
    { scenario?: string; id?: string; reading?: string; readings?: string[] }[]
  >(`/scenarios?dataset=${encodeURIComponent(dataset)}`, { role });
  const row = rows[0];
  if (!row) return null;
  return {
    scenario: row.scenario ?? row.id ?? "",
    reading: row.reading ?? row.readings?.[0] ?? "corrected",
  };
}

export function useCreateCustomIncident() {
  return useDatasetMutation<CustomIncident, Dataset>(async (body, role) => {
    if (isMockMode())
      return mockAdd({
        id: `custom-${Date.now().toString(36)}`,
        label: `Custom: ${body.name}`,
        source: "custom",
        seed: null,
        created_at: new Date().toISOString(),
        scenarios: 1,
      });
    return send<Dataset>("/datasets/custom", {
      role,
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  });
}
