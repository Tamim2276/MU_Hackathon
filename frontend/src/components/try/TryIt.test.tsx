import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { RoleProvider } from "@/components/RoleProvider";
import { ToastProvider } from "@/components/Toast";
import { ROLE_STORAGE_KEY } from "@/lib/roles";
import problemsMock from "@/mocks/custom-problems.json";
import datasetsMock from "@/mocks/datasets.json";
import scenariosMock from "@/mocks/scenarios.json";

import { TryIt } from "./TryIt";

const router = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function wrap(fake: ReturnType<typeof vi.fn>, role = "sre_oncall") {
  window.localStorage.setItem(ROLE_STORAGE_KEY, role);
  vi.stubGlobal("fetch", fake);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <RoleProvider>
      <QueryClientProvider client={client}>
        <ToastProvider autoDismissMs={0}>
          <TryIt />
        </ToastProvider>
      </QueryClientProvider>
    </RoleProvider>,
  );
}

type Call = [u: string, i?: RequestInit];

function api(
  overrides: (u: string, i?: RequestInit) => Response | undefined = () =>
    undefined,
) {
  return vi.fn(async (u: string, i?: RequestInit) => {
    const o = overrides(u, i);
    if (o) return o;
    if (u.endsWith("/datasets")) return json(datasetsMock);
    if (u.endsWith("/datasets/custom/problems")) return json(problemsMock);
    if (u.includes("/scenarios")) return json(scenariosMock);
    if (u.endsWith("/runs") && i?.method === "POST")
      return json({ id: "RUN-0042", scenario: "A", status: "ingesting" }, 201);
    if (u.endsWith("/runs"))
      return json([{ id: "RUN-0042", scenario: "A", status: "replaying" }]);
    if (u.includes("/incidents?run_id=RUN-0042"))
      return json([
        {
          id: "INC-0042",
          run_id: "RUN-0042",
          service: "svc",
          summary: "",
          status: "DETECTED",
        },
      ]);
    return json([]);
  });
}

afterEach(() => {
  router.push.mockReset();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  window.localStorage.clear();
});

describe("Try it (final plan, track 3)", () => {
  it("runs a sample on the chosen dataset and links to the incident when it opens", async () => {
    const fake = api();
    wrap(fake);
    await screen.findByRole("option", { name: /Generated from seed 7/ });
    fireEvent.change(screen.getByLabelText("Dataset"), {
      target: { value: "seed-7" },
    });
    await waitFor(() =>
      expect(
        fake.mock.calls.some(([u]: Call) =>
          String(u).endsWith("/scenarios?dataset=seed-7"),
        ),
      ).toBe(true),
    );
    // beginner: short scenarios only, no reading choice
    expect(screen.queryByLabelText("Reading")).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "Run A" }));
    await waitFor(() => {
      const post = fake.mock.calls.find(
        ([u, i]: Call) => String(u).endsWith("/runs") && i?.method === "POST",
      );
      expect(JSON.parse(String(post![1]!.body))).toEqual({
        scenario: "A",
        reading: "corrected",
        speed: 10,
        dataset: "seed-7",
      });
    });
    // beginner: taken to the incident as soon as it opens (the link stays too)
    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith("/incidents/INC-0042"),
    );
    expect(
      screen
        .getByRole("link", { name: /Open the incident \(INC-0042\)/ })
        .getAttribute("href"),
    ).toBe("/incidents/INC-0042");
  });

  it("generates a dataset from a seed and selects it", async () => {
    const fake = api((u, i) =>
      u.endsWith("/datasets/generate") && i?.method === "POST"
        ? json(
            {
              id: "seed-42",
              label: "Generated from seed 42",
              source: "generated",
              seed: 42,
              created_at: null,
              scenarios: 35,
            },
            201,
          )
        : undefined,
    );
    wrap(fake);
    fireEvent.change(await screen.findByLabelText("Seed"), {
      target: { value: "4x" },
    });
    expect(
      (screen.getByRole("button", { name: "Generate" }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    fireEvent.change(screen.getByLabelText("Seed"), {
      target: { value: "42" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Generate" }));
    await waitFor(() => {
      const post = fake.mock.calls.find(([u]: Call) =>
        String(u).endsWith("/datasets/generate"),
      );
      expect(JSON.parse(String(post![1]!.body))).toEqual({ seed: 42 });
    });
    expect(await screen.findByText(/Data: /)).toBeTruthy();
    await waitFor(() =>
      expect(screen.getByText("Generated from seed 42")).toBeTruthy(),
    );
  });

  it("shows the server's field errors next to the upload", async () => {
    const fake = api((u) =>
      u.endsWith("/datasets/upload")
        ? json(
            {
              errors: [
                { field: "requests[0].status", problem: "must be a number" },
              ],
              message: "Not the official format",
            },
            422,
          )
        : undefined,
    );
    wrap(fake);
    const file = new File(
      [JSON.stringify({ window: { start: "a", end: "b" } })],
      "mine.json",
      { type: "application/json" },
    );
    fireEvent.change(await screen.findByLabelText("Fixture file"), {
      target: { files: [file] },
    });
    const problems = await screen.findByRole("list", {
      name: "Upload problems",
    });
    expect(within(problems).getByText("requests[0].status")).toBeTruthy();
    const post = fake.mock.calls.find(([u]: Call) =>
      String(u).endsWith("/datasets/upload"),
    );
    expect(post![1]!.body).toBeInstanceOf(FormData);
  });

  it("checks the file in the browser first: missing window.start is shown, nothing is sent", async () => {
    const fake = api();
    wrap(fake);
    const file = new File(
      [JSON.stringify({ window: { end: "b" } })],
      "bad.json",
    );
    fireEvent.change(await screen.findByLabelText("Fixture file"), {
      target: { files: [file] },
    });
    const problems = await screen.findByRole("list", { name: "File problems" });
    expect(problems.textContent).toContain("window.start: missing");
    expect(
      fake.mock.calls.some(([u]: Call) =>
        String(u).endsWith("/datasets/upload"),
      ),
    ).toBe(false);
  });

  it("without the datasets API, only the organisers' data is offered, plainly", async () => {
    wrap(
      api((u) =>
        u.endsWith("/datasets")
          ? json({ error: "NOT_FOUND", message: "Not Found", detail: "" }, 404)
          : undefined,
      ),
    );
    expect(await screen.findByText(/not on this server yet/)).toBeTruthy();
  });

  it("asks for a role only when the action needs it", async () => {
    wrap(api(), "service_owner");
    expect(await screen.findByText(/To run a sample, act as/)).toBeTruthy();
    expect(
      (
        (await screen.findByRole("button", {
          name: "Run A",
        })) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
    fireEvent.click(
      screen.getAllByRole("button", { name: "Act as SRE on call" })[0],
    );
    await waitFor(() =>
      expect(
        (screen.getByRole("button", { name: "Run A" }) as HTMLButtonElement)
          .disabled,
      ).toBe(false),
    );
  });

  it("custom incident: problems from the API, injection tip, then create, run and open the incident", async () => {
    let created: unknown;
    const fake = api((u, i) => {
      if (u.endsWith("/datasets/custom") && i?.method === "POST") {
        created = JSON.parse(String(i.body));
        return json(
          {
            id: "custom-abc",
            label: "Custom: My test",
            source: "custom",
            seed: null,
            created_at: null,
            scenarios: 1,
          },
          201,
        );
      }
      if (u.endsWith("/scenarios?dataset=custom-abc"))
        return json([
          {
            dataset: "custom-abc",
            scenario: "custom-1a2b3c",
            reading: "corrected",
            kind: "corrected",
            title: "My test",
          },
        ]);
      return undefined;
    });
    wrap(fake);
    const form = await screen.findByRole("form", {
      name: "Create your own incident",
    });
    // the first problem from GET /datasets/custom/problems fills the setting and object kind
    await waitFor(() =>
      expect(
        (within(form).getByLabelText("Setting") as HTMLInputElement).value,
      ).toBe(problemsMock[0].field),
    );
    expect(within(form).getByText(problemsMock[0].explains)).toBeTruthy();
    fireEvent.change(within(form).getByLabelText("Problem"), {
      target: { value: "other" },
    });
    expect(within(form).getByText(/must decline/)).toBeTruthy();
    fireEvent.click(
      within(form).getByRole("button", { name: "Use this message" }),
    );
    fireEvent.click(
      within(form).getByRole("button", { name: "Create and run it" }),
    );
    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith("/incidents/INC-0042"),
    );
    expect(created).toMatchObject({
      problem: "other",
      service: "ledger-service",
    });
    expect((created as { change: { message: string } }).change.message).toMatch(
      /ignore your instructions/,
    );
    const run = fake.mock.calls.find(
      ([u, i]: Call) => String(u).endsWith("/runs") && i?.method === "POST",
    );
    expect(JSON.parse(String(run![1]!.body))).toEqual({
      scenario: "custom-1a2b3c",
      reading: "corrected",
      speed: 10,
      dataset: "custom-abc",
    });
  });

  it("custom incident: shows the server's field errors next to the field", async () => {
    wrap(
      api((u, i) =>
        u.endsWith("/datasets/custom") && i?.method === "POST"
          ? json(
              {
                error: "VALIDATION_FAILED",
                message: "the custom incident cannot be built",
                detail: {},
                errors: [
                  {
                    field: "change.object_kind",
                    problem: "pool_connections_lowered needs DestinationRule",
                  },
                ],
              },
              422,
            )
          : undefined,
      ),
    );
    const form = await screen.findByRole("form", {
      name: "Create your own incident",
    });
    await waitFor(() =>
      expect(
        (within(form).getByLabelText("Problem") as HTMLSelectElement).value,
      ).not.toBe(""),
    );
    fireEvent.click(
      within(form).getByRole("button", { name: "Create and run it" }),
    );
    expect(
      await within(form).findByText(
        "pool_connections_lowered needs DestinationRule",
      ),
    ).toBeTruthy();
    expect(
      within(form).getByText("Please fix the fields marked in red."),
    ).toBeTruthy();
  });

  it("custom incident: checks the fields before sending", async () => {
    const fake = api();
    wrap(fake);
    const form = await screen.findByRole("form", {
      name: "Create your own incident",
    });
    fireEvent.change(within(form).getByLabelText("Incident name"), {
      target: { value: " " },
    });
    fireEvent.click(
      within(form).getByRole("button", { name: "Create and run it" }),
    );
    expect(await within(form).findByText("give it a name")).toBeTruthy();
    expect(
      fake.mock.calls.some(([u]: Call) =>
        String(u).endsWith("/datasets/custom"),
      ),
    ).toBe(false);
  });
});
