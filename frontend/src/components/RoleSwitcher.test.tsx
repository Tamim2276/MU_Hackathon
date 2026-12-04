import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ROLE_STORAGE_KEY } from "@/lib/roles";

import { RoleProvider, useRole } from "./RoleProvider";
import { RoleSwitcher } from "./RoleSwitcher";

function CurrentRole() {
  return <output>{useRole().role}</output>;
}

function setup() {
  render(
    <RoleProvider>
      <RoleSwitcher />
      <CurrentRole />
    </RoleProvider>,
  );
}

describe("RoleSwitcher", () => {
  it("offers the four demo roles and defaults to SRE on call", () => {
    setup();
    expect(screen.getAllByRole("option")).toHaveLength(4);
    expect(screen.getByRole("status").textContent).toBe("sre_oncall");
  });

  it("switches role and stores it", () => {
    setup();
    fireEvent.change(screen.getByLabelText("Role"), {
      target: { value: "service_owner" },
    });
    expect(screen.getByRole("status").textContent).toBe("service_owner");
    expect(window.localStorage.getItem(ROLE_STORAGE_KEY)).toBe("service_owner");
  });

  it("restores a saved role", () => {
    window.localStorage.setItem(ROLE_STORAGE_KEY, "eng_manager");
    setup();
    expect(screen.getByRole("status").textContent).toBe("eng_manager");
  });

  it("falls back to the default for a tampered value", () => {
    window.localStorage.setItem(ROLE_STORAGE_KEY, "admin");
    setup();
    expect(screen.getByRole("status").textContent).toBe("sre_oncall");
  });
});
