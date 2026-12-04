"use client";

import clsx from "clsx";
import Link from "next/link";
import { usePathname } from "next/navigation";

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
      className="flex gap-1 border-b border-slate-200 bg-white px-4"
    >
      {NAV_ITEMS.map((item) => {
        const active = isActive(item.href, pathname);
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            className={clsx(
              "border-b-2 px-3 py-2 text-sm",
              active
                ? "border-emerald-600 font-semibold text-emerald-700"
                : "border-transparent text-slate-600 hover:text-slate-900",
            )}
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
      className="flex gap-1 border-b border-slate-200 bg-white px-4"
    >
      {NAV_ITEMS.map((item) => (
        <Link
          key={item.href}
          href={item.href}
          className="border-b-2 border-transparent px-3 py-2 text-sm text-slate-600"
        >
          {item.label}
        </Link>
      ))}
    </nav>
  );
}
