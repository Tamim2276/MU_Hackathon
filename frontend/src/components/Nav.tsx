"use client";

import clsx from "clsx";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

/** Tab look: roomy padding, clear hover (tinted background + darker text), underline for the current page. */
const NAV_LINK =
  "-mb-px rounded-t-md border-b-2 px-4 py-3 text-sm font-medium whitespace-nowrap transition-colors duration-150";
const NAV_ACTIVE =
  "border-emerald-700 bg-emerald-50 font-semibold text-emerald-800";
const NAV_IDLE =
  "border-transparent text-slate-700 hover:border-slate-400 hover:bg-slate-100 hover:text-slate-900";

/** What a beginner needs (final plan, track 3): Home · Try it · Incidents · Agent. */
export const NAV_ITEMS = [
  { href: "/", label: "Home" },
  { href: "/try", label: "Try it" },
  { href: "/incidents", label: "Incidents" },
  { href: "/agent", label: "Agent" },
] as const;

/** Everything else, under "Advanced ▾". */
export const ADVANCED_ITEMS = [
  { href: "/scenarios", label: "Scenarios (all runs)" },
  { href: "/config", label: "Config" },
  { href: "/learn", label: "Learn" },
  { href: "/releases", label: "Releases" },
  { href: "/system", label: "System" },
] as const;

/** "/" matches only itself; other items also match their sub-pages (/incidents/INC-1). */
export function isActive(href: string, pathname: string): boolean {
  return href === "/"
    ? pathname === "/"
    : pathname === href || pathname.startsWith(`${href}/`);
}

function Advanced({ pathname }: { pathname: string }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const current = ADVANCED_ITEMS.find((i) => isActive(i.href, pathname));
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node))
        setOpen(false);
    };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  return (
    <div ref={box} className="relative">
      <button
        type="button"
        aria-expanded={open}
        aria-haspopup="true"
        onClick={() => setOpen((o) => !o)}
        className={clsx(NAV_LINK, current ? NAV_ACTIVE : NAV_IDLE)}
      >
        {current ? `Advanced: ${current.label}` : "Advanced"} ▾
      </button>
      {open && (
        <ul
          aria-label="Advanced"
          className="absolute right-0 z-30 mt-1 flex min-w-52 flex-col rounded-md border border-slate-300 bg-white py-1 shadow-lg"
        >
          {ADVANCED_ITEMS.map((item) => (
            <li key={item.href}>
              <Link
                href={item.href}
                aria-current={
                  isActive(item.href, pathname) ? "page" : undefined
                }
                onClick={() => setOpen(false)}
                className="block px-4 py-2 text-sm text-slate-800 hover:bg-emerald-50"
              >
                {item.label}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function Nav() {
  const pathname = usePathname() ?? "/";
  return (
    <nav
      aria-label="Main"
      className="flex items-end gap-1 border-b border-slate-300 bg-white px-6"
    >
      {NAV_ITEMS.map((item) => {
        const active = isActive(item.href, pathname);
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            className={clsx(NAV_LINK, active ? NAV_ACTIVE : NAV_IDLE)}
          >
            {item.label}
          </Link>
        );
      })}
      <div className="ml-auto">
        <Advanced pathname={pathname} />
      </div>
    </nav>
  );
}

/** Same links without the active marker; shown while the URL is not known yet (static render). */
export function NavFallback() {
  return (
    <nav
      aria-label="Main"
      className="flex items-end gap-1 border-b border-slate-300 bg-white px-6"
    >
      {NAV_ITEMS.map((item) => (
        <Link
          key={item.href}
          href={item.href}
          className={clsx(NAV_LINK, NAV_IDLE)}
        >
          {item.label}
        </Link>
      ))}
    </nav>
  );
}
