import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";

import { describeError, ToastProvider, useToast } from "./Toast";

function Thrower({ err }: { err: unknown }) {
  const { showError } = useToast();
  return (
    <button type="button" onClick={() => showError(err)}>
      fail
    </button>
  );
}

describe("Toast", () => {
  it("shows a 409 with its code, message and detail", () => {
    const err = new ApiError(
      409,
      "RECENT_HUMAN_CHANGE",
      "farhana.akter changed DestinationRule/ledger-service 10 min ago",
      "State kept in AWAITING_APPROVAL; ask for a review",
    );
    render(
      <ToastProvider autoDismissMs={0}>
        <Thrower err={err} />
      </ToastProvider>,
    );
    fireEvent.click(screen.getByText("fail"));
    const toast = screen.getByRole("alert");
    expect(toast.textContent).toContain("RECENT_HUMAN_CHANGE (409)");
    expect(toast.textContent).toContain("10 min ago");
    expect(toast.textContent).toContain("ask for a review");
  });

  it("can be dismissed and dismisses itself after a while", () => {
    vi.useFakeTimers();
    render(
      <ToastProvider autoDismissMs={5000}>
        <Thrower err={new Error("boom")} />
      </ToastProvider>,
    );
    fireEvent.click(screen.getByText("fail"));
    fireEvent.click(screen.getByText("fail"));
    expect(screen.getAllByRole("alert")).toHaveLength(2);
    fireEvent.click(screen.getAllByLabelText("Dismiss")[0]);
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    act(() => vi.advanceTimersByTime(5000));
    expect(screen.queryAllByRole("alert")).toHaveLength(0);
    vi.useRealTimers();
  });

  it("describes network failures and unknown errors", () => {
    expect(
      describeError(
        new ApiError(0, "NETWORK_ERROR", "Platform API unreachable", ""),
      ).title,
    ).toBe("NETWORK_ERROR (no response)");
    expect(describeError("weird").message).toBe("weird");
  });
});
