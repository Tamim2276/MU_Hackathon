import { apiBase, isMockMode } from "@/api/config";
import { findMock } from "@/api/mocks";
import type { ErrorBody } from "@/api/types";
import { clearReadOnly, markReadOnly } from "@/lib/readOnly";
import { loadActorName } from "@/lib/prefs";
import type { RoleId } from "@/lib/roles";

/** A failed call, carrying the §12 error body so the UI can show message + detail. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly detail: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** X-Actor: the name the user typed in the top bar, else the demo actor of the role (BUILD_PLAN 5.9). */
export function actorFor(role: RoleId): string {
  const name = typeof window === "undefined" ? "" : loadActorName();
  return name || `demo-${role}`;
}

export function roleHeaders(role: RoleId): Record<string, string> {
  return { "X-Role": role, "X-Actor": actorFor(role) };
}

function isErrorBody(value: unknown): value is ErrorBody {
  return (
    typeof value === "object" &&
    value !== null &&
    "error" in value &&
    "message" in value
  );
}

async function toApiError(res: Response): Promise<ApiError> {
  const body: unknown = await res.json().catch(() => null);
  if (isErrorBody(body))
    return new ApiError(
      res.status,
      body.error,
      body.message,
      body.detail ?? "",
    );
  return new ApiError(
    res.status,
    `HTTP_${res.status}`,
    res.statusText || "Request failed",
    "",
  );
}

export type ApiRequest = {
  role: RoleId;
  method?: "GET" | "POST" | "PUT" | "PATCH";
  body?: unknown;
  headers?: Record<string, string>;
};

/** One call to the platform API (through nginx). Every request carries the acting role. */
export async function apiFetch<T>(path: string, req: ApiRequest): Promise<T> {
  return (await apiFetchWithStatus<T>(path, req)).body;
}

/**
 * Same call, also returning the HTTP status — needed where 202 and 200 mean different things
 * (POST /actions: 202 = first execution queued, 200 = idempotent replay of the same key).
 */
export async function apiFetchWithStatus<T>(
  path: string,
  req: ApiRequest,
): Promise<{ status: number; body: T }> {
  const method = req.method ?? "GET";
  if (isMockMode()) {
    const mock = findMock(path);
    if (method !== "GET" || mock === undefined) {
      throw new ApiError(
        404,
        "NOT_FOUND",
        `No mock data for ${method} ${path}`,
        "Mock mode only serves section 6.5 GETs.",
      );
    }
    return { status: 200, body: structuredClone(mock) as T };
  }
  let res: Response;
  try {
    res = await fetch(`${apiBase()}${path}`, {
      method,
      headers: {
        Accept: "application/json",
        ...(req.body !== undefined
          ? { "Content-Type": "application/json" }
          : {}),
        ...roleHeaders(req.role),
        ...req.headers,
      },
      body: req.body !== undefined ? JSON.stringify(req.body) : undefined,
    });
  } catch (err) {
    throw new ApiError(
      0,
      "NETWORK_ERROR",
      "Platform API unreachable",
      String(err),
    );
  }
  if (!res.ok) {
    const err = await toApiError(res);
    if (err.code === "READ_ONLY_MODE") markReadOnly();
    throw err;
  }
  if (method !== "GET") clearReadOnly(); // a write went through: the audit store is reachable again
  return { status: res.status, body: (await res.json()) as T };
}
