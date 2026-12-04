import { RoleSwitcher } from "@/components/RoleSwitcher";

/** Instance and version come from /system/status in A7; until then the bar says so plainly. */
export function TopBar({
  instance,
  version,
}: {
  instance?: string;
  version?: string;
}) {
  return (
    <header className="flex items-center justify-between gap-4 bg-slate-900 px-6 py-4 text-white">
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
      <RoleSwitcher />
    </header>
  );
}
