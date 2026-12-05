import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { actorFor } from "@/api/client";
import type { IncidentDetail } from "@/api/types";
import { RoleProvider } from "@/components/RoleProvider";
import { TopBar } from "@/components/TopBar";
import { ROLE_STORAGE_KEY } from "@/lib/roles";
import incidentMock from "@/mocks/incident.json";

import { DoNowCard } from "./DoNowCard";
import { StepBar } from "./StepBar";

const incident = incidentMock as IncidentDetail;

function withRole(node: React.ReactNode, role = "sre_oncall") {
  window.localStorage.setItem(ROLE_STORAGE_KEY, role);
  const client = new QueryClient();
  return render(
    <RoleProvider>
      <QueryClientProvider client={client}>{node}</QueryClientProvider>
    </RoleProvider>,
  );
}

afterEach(() => {
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe("StepBar", () => {
  it("ticks done steps and highlights the current one", () => {
    const onOpen = vi.fn();
    render(
      <StepBar status="AWAITING_APPROVAL" closed={false} onOpen={onOpen} />,
    );
    const steps = within(
      screen.getByRole("list", { name: "Incident steps" }),
    ).getAllByRole("listitem");
    expect(steps).toHaveLength(6);
    expect(steps[0].textContent).toContain("(done)");
    expect(steps[4].getAttribute("aria-current")).toBe("step");
    expect(steps[5].textContent).toContain("(todo)");
    fireEvent.click(within(steps[1]).getByRole("button"));
    expect(onOpen).toHaveBeenCalledWith("Cause");
  });

  it("marks a step that needs a person", () => {
    render(<StepBar status="NEEDS_REVIEW" closed={false} />);
    expect(screen.getByText("(blocked)")).toBeTruthy();
  });
});

describe("DoNowCard", () => {
  it("one main button that opens where the action is", () => {
    const onOpen = vi.fn();
    withRole(
      <DoNowCard
        incident={{ ...incident, status: "AWAITING_APPROVAL" }}
        onOpen={onOpen}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Approve the fix →" }));
    expect(onOpen).toHaveBeenCalledWith("Plan & actions");
  });

  it("asks for the right role only when needed, then lets the user act", async () => {
    withRole(
      <DoNowCard
        incident={{ ...incident, status: "AWAITING_APPROVAL" }}
        onOpen={vi.fn()}
      />,
      "service_owner",
    );
    expect(screen.getByText(/To approve the fix, act as/)).toBeTruthy();
    expect(
      (
        screen.getByRole("button", {
          name: "Approve the fix →",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Act as SRE on call" }));
    await waitFor(() =>
      expect(
        (
          screen.getByRole("button", {
            name: "Approve the fix →",
          }) as HTMLButtonElement
        ).disabled,
      ).toBe(false),
    );
  });

  it("says to wait while the machine works", () => {
    withRole(
      <DoNowCard
        incident={{ ...incident, status: "VERIFYING" }}
        onOpen={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("heading", {
        name: /Wait: checking that users recovered/,
      }),
    ).toBeTruthy();
  });
});

describe("Top bar: Beginner / Expert and your name", () => {
  it("beginner by default hides the role picker; expert shows it; the choice is remembered", async () => {
    withRole(<TopBar />);
    expect(
      screen
        .getByRole("button", { name: "Beginner" })
        .getAttribute("aria-pressed"),
    ).toBe("true");
    expect(screen.queryByLabelText("Role")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Expert" }));
    expect(await screen.findByLabelText("Role")).toBeTruthy();
    expect(window.localStorage.getItem("chabagan.mode")).toBe("expert");
  });

  it("your name is saved and sent as X-Actor instead of the demo actor", () => {
    withRole(<TopBar />);
    expect(actorFor("sre_oncall")).toBe("demo-sre_oncall");
    const box = screen.getByLabelText("Your name");
    fireEvent.change(box, { target: { value: "Ariful <script>" } });
    fireEvent.blur(box);
    expect(actorFor("sre_oncall")).toBe("Ariful script");
  });
});
