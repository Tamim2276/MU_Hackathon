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
    <header className="flex items-center justify-between bg-slate-900 px-4 py-3 text-white">
      <div className="flex items-baseline gap-3">
        <span className="text-lg font-semibold">CHA-BAGAN OPS AI</span>
        <span className="text-xs text-slate-300">
          {instance && version
            ? `instance ${instance} · v${version}`
            : "API not connected"}
        </span>
      </div>
      <RoleSwitcher />
    </header>
  );
}
