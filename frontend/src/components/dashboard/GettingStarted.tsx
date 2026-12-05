"use client";

import Link from "next/link";

import { useMode } from "@/lib/prefs";

const STEPS = [
  {
    n: "1",
    title: "Make an incident happen",
    text: "On Try it, press Run on a sample (or generate new data first).",
  },
  {
    n: "2",
    title: "Watch the AI work",
    text: "It notices users failing, finds the cause and prepares a fix.",
  },
  {
    n: "3",
    title: "Approve the fix",
    text: "The incident page tells you what to do now. One button at a time.",
  },
];

/** Home for a newcomer (final plan, track 3, step 3): "New here? Try it in 3 steps". Beginner mode only. */
export function GettingStarted() {
  const [mode] = useMode();
  if (mode === "expert") return null;
  return (
    <section
      aria-label="New here?"
      className="card flex flex-col gap-4 border-2 border-emerald-700 p-5"
    >
      <div>
        <h2 className="text-xl font-semibold text-slate-900">
          New here? Try it in 3 steps
        </h2>
        <p className="text-sm text-slate-700">
          This app watches a set of services, notices when users fail, finds
          why, and fixes it with your approval.
        </p>
      </div>
      <ol className="grid gap-3 md:grid-cols-3">
        {STEPS.map((s) => (
          <li key={s.n} className="flex gap-3">
            <span
              aria-hidden
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-emerald-700 font-bold text-white"
            >
              {s.n}
            </span>
            <span>
              <span className="block font-semibold">{s.title}</span>
              <span className="text-sm text-slate-700">{s.text}</span>
            </span>
          </li>
        ))}
      </ol>
      <Link
        href="/try"
        className="btn-primary self-start px-6 py-3 text-base no-underline"
      >
        Start: Try it →
      </Link>
    </section>
  );
}
