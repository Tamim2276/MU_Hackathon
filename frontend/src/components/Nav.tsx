"use client";

import clsx from "clsx";
import Link from "next/link";
import { usePathname } from "next/navigation";

/** Tab look: roomy padding, clear hover (tinted background + darker text), underline for the current page. */
const NAV_LINK =
  "-mb-px rounded-t-md border-b-2 px-4 py-3 text-sm font-medium whitespace-nowrap transition-colors duration-150";
const NAV_ACTIVE =
  "border-emerald-700 bg-emerald-50 font-semibold text-emerald-800";
const NAV_IDLE =
  "border-transparent text-slate-700 hover:border-slate-400 hover:bg-slate-100 hover:text-slate-900";

export const NAV_ITEMS = [
  { href: "/", label: "Dashboard" },
  { href: "/scenarios", label: "Scenarios" },
  { href: "/incidents", label: "Incidents" },
  { href: "/agent", label: "Agent" },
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

export function Nav() {
  const pathname = usePathname() ?? "/";
  return (
    <nav
      aria-label="Main"
      className="flex gap-1 overflow-x-auto border-b border-slate-300 bg-white px-6"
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
    </nav>
  );
}

/** Same links without the active marker; shown while the URL is not known yet (static render). */
export function NavFallback() {
  return (
    <nav
      aria-label="Main"
      className="flex gap-1 overflow-x-auto border-b border-slate-300 bg-white px-6"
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
