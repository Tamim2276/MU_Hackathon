import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiFetch, roleHeaders } from "@/api/client";
import { useSystemStatus } from "@/api/hooks";
import { RoleProvider } from "@/components/RoleProvider";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("apiFetch (live mode)", () => {
  it("sends the acting role as X-Role and X-Actor to the configured base URL", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE", "http://lb.test:8080");
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse(200, { ok: true }));
    vi.stubGlobal("fetch", fetchMock);

    await apiFetch("/incidents", { role: "platform_engineer" });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://lb.test:8080/incidents");
    expect(init.headers["X-Role"]).toBe("platform_engineer");
    expect(init.headers["X-Actor"]).toBe("demo-platform_engineer");
  });

  it("sends a JSON body with Content-Type and keeps extra headers (Idempotency-Key)", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse(202, { execution_id: "EXE-1" }));
    vi.stubGlobal("fetch", fetchMock);

    await apiFetch("/incidents/INC-1/actions", {
      role: "sre_oncall",
      method: "POST",
      body: { action_id: "ACT-1" },
      headers: { "Idempotency-Key": "k-1" },
    });

    const init = fetchMock.mock.calls[0][1];
    expect(init.method).toBe("POST");
    expect(init.body).toBe(JSON.stringify({ action_id: "ACT-1" }));
    expect(init.headers["Content-Type"]).toBe("application/json");
    expect(init.headers["Idempotency-Key"]).toBe("k-1");
  });

  it("turns a §12 error body into an ApiError with code, message and detail", async () => {
    const body = {
      error: "APPROVAL_MISSING",
      message: "Approval missing for ACT-1",
      detail: "Ask a platform engineer",
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(409, body)));

    const err = await apiFetch("/x", { role: "sre_oncall" }).catch(
      (e: unknown) => e,
    );
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({
      status: 409,
      code: "APPROVAL_MISSING",
      message: body.message,
      detail: body.detail,
    });
  });

  it("handles a non-JSON error and an unreachable API", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response("bad gateway", {
          status: 502,
          statusText: "Bad Gateway",
        }),
      ),
    );
    await expect(apiFetch("/x", { role: "sre_oncall" })).rejects.toMatchObject({
      code: "HTTP_502",
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("fetch failed")),
    );
    await expect(apiFetch("/x", { role: "sre_oncall" })).rejects.toMatchObject({
      status: 0,
      code: "NETWORK_ERROR",
    });
  });

  it("roleHeaders covers every role", () => {
    expect(roleHeaders("eng_manager")).toEqual({
      "X-Role": "eng_manager",
      "X-Actor": "demo-eng_manager",
    });
  });
});

describe("apiFetch (mock mode)", () => {
  it("answers section 6.5 GETs from mock files without calling fetch", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_MOCK", "1");
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const ind = await apiFetch<{ service: string; sli: number }>(
      "/indicators?run_id=R&service=payments-api",
      {
        role: "sre_oncall",
      },
    );
    expect(ind.service).toBe("payments-api");
    expect(ind.sli).toBeCloseTo(0.9993);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns a copy, so a page cannot change the shared mock", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_MOCK", "1");
    const a = await apiFetch<{ kill_switch: boolean }>("/system/status", {
      role: "sre_oncall",
    });
    a.kill_switch = true;
    const b = await apiFetch<{ kill_switch: boolean }>("/system/status", {
      role: "sre_oncall",
    });
    expect(b.kill_switch).toBe(false);
  });

  it("answers 404 for a path with no mock and for writes", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_MOCK", "1");
    await expect(
      apiFetch("/releases", { role: "sre_oncall" }),
    ).rejects.toMatchObject({ status: 404 });
    await expect(
      apiFetch("/system/status", { role: "sre_oncall", method: "POST" }),
    ).rejects.toMatchObject({
      status: 404,
    });
  });
});

describe("hooks", () => {
  it("useSystemStatus returns the mock status in mock mode", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_MOCK", "1");
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <RoleProvider>
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      </RoleProvider>
    );
    const { result } = renderHook(() => useSystemStatus(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.instances).toHaveLength(2);
    expect(result.current.data?.read_only).toBe(false);
  });
});
