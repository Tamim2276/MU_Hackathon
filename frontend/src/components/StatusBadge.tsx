import clsx from "clsx";
import {
  CircleAlert,
  CircleCheck,
  CircleHelp,
  CircleX,
  Info,
} from "lucide-react";

/** Health-style badge: icon + word + colour, so the meaning never depends on colour alone. */
export type Tone = "ok" | "warn" | "bad" | "unknown" | "info";

const STYLE: Record<Tone, { cls: string; Icon: typeof CircleCheck }> = {
  ok: {
    cls: "border-emerald-700 bg-emerald-50 text-emerald-800",
    Icon: CircleCheck,
  },
  warn: {
    cls: "border-amber-600 bg-amber-50 text-amber-900",
    Icon: CircleAlert,
  },
  bad: { cls: "border-red-700 bg-red-50 text-red-800", Icon: CircleX },
  unknown: {
    cls: "border-slate-400 bg-slate-50 text-slate-700",
    Icon: CircleHelp,
  },
  info: { cls: "border-sky-700 bg-sky-50 text-sky-900", Icon: Info },
};

export function StatusBadge({
  tone,
  children,
}: {
  tone: Tone;
  children: React.ReactNode;
}) {
  const { cls, Icon } = STYLE[tone];
  return (
    <span
      className={clsx(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold",
        cls,
      )}
    >
      <Icon aria-hidden className="h-3.5 w-3.5" />
      {children}
    </span>
  );
}
