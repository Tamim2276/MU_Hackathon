"use client";

import { useId, useState } from "react";

import { GLOSSARY, type GlossaryTerm } from "@/lib/glossary";
import { useMode } from "@/lib/prefs";

/** A term with a "?" that explains it in plain words (beginner mode only; experts see the word). */
export function Term({
  term,
  children,
}: {
  term: GlossaryTerm;
  children?: React.ReactNode;
}) {
  const [mode] = useMode();
  const [open, setOpen] = useState(false);
  const id = useId();
  const text = children ?? term;
  if (mode === "expert") return <>{text}</>;
  return (
    <span className="relative inline-flex items-baseline gap-1">
      <span>{text}</span>
      <button
        type="button"
        aria-label={`What is ${term}?`}
        aria-expanded={open}
        aria-describedby={open ? id : undefined}
        title={GLOSSARY[term]}
        onClick={() => setOpen((o) => !o)}
        onBlur={() => setOpen(false)}
        className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-slate-500 text-[10px] font-bold leading-none text-slate-700 hover:bg-slate-100"
      >
        ?
      </button>
      {open && (
        <span
          id={id}
          role="tooltip"
          className="absolute top-6 left-0 z-20 w-72 rounded-md border border-slate-300 bg-white p-2 text-xs font-normal text-slate-800 shadow-lg"
        >
          {GLOSSARY[term]}
        </span>
      )}
    </span>
  );
}
