"use client";

import { ModeSwitch, NameBox } from "@/components/ModeSwitch";
import { RoleSwitcher } from "@/components/RoleSwitcher";
import { useMode } from "@/lib/prefs";

/**
 * Top bar: answering instance and version, Beginner / Expert, your name, and (expert mode) the role.
 * Beginner mode asks for a role only where an action needs one (ActAs).
 */
export function TopBar({
  instance,
  version,
}: {
  instance?: string;
  version?: string;
}) {
  const [mode] = useMode();
  return (
    <header className="flex flex-wrap items-center justify-between gap-4 bg-slate-900 px-6 py-3 text-white">
      <div className="flex items-baseline gap-3">
        <span className="text-lg font-semibold tracking-tight">
          CHA-BAGAN OPS AI
        </span>
        <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs text-slate-200">
          {instance && version
            ? `instance ${instance} · v${version}`
            : "API not connected"}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-4">
        <ModeSwitch />
        <NameBox />
        {mode === "expert" && <RoleSwitcher />}
      </div>
    </header>
  );
}
