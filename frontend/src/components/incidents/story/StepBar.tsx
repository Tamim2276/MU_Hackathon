"use client";

import clsx from "clsx";

import type { IncidentStatus } from "@/api/types";
import {
  currentStep,
  STEPS,
  stepBlocked,
  STEP_TAB,
  type DetailTab,
} from "@/lib/story";

/** ① What happened → … → ⑥ Is it fixed?, from the incident status; done steps ticked, current one highlighted. */
export function StepBar({
  status,
  closed,
  onOpen,
}: {
  status: IncidentStatus;
  closed: boolean;
  onOpen?: (tab: DetailTab) => void;
}) {
  const at = currentStep(status, closed);
  const blocked = stepBlocked(status);
  return (
    <ol
      aria-label="Incident steps"
      className="grid grid-cols-2 gap-2 md:grid-cols-6"
    >
      {STEPS.map((step, i) => {
        const state =
          i < at
            ? "done"
            : i === at
              ? blocked
                ? "blocked"
                : "current"
              : "todo";
        return (
          <li
            key={step}
            aria-current={
              state === "current" || state === "blocked" ? "step" : undefined
            }
          >
            <button
              type="button"
              onClick={() => onOpen?.(STEP_TAB[step])}
              className={clsx(
                "flex w-full items-center gap-2 rounded-md border px-3 py-2 text-left text-sm transition-colors",
                state === "done" &&
                  "border-emerald-700 bg-emerald-50 text-emerald-900",
                state === "current" &&
                  "border-sky-700 bg-sky-50 font-semibold text-sky-900 ring-2 ring-sky-300",
                state === "blocked" &&
                  "border-amber-600 bg-amber-50 font-semibold text-amber-900 ring-2 ring-amber-300",
                state === "todo" && "border-slate-300 bg-white text-slate-600",
              )}
            >
              <span
                aria-hidden
                className={clsx(
                  "flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold",
                  state === "done"
                    ? "bg-emerald-700 text-white"
                    : "border border-current",
                )}
              >
                {state === "done" ? "✓" : i + 1}
              </span>
              <span>
                {step}
                <span className="sr-only"> ({state})</span>
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}
