"use client";

import { useState } from "react";

import { useActorName, useMode } from "@/lib/prefs";

/** Beginner / Expert switch for the top bar (beginner by default, remembered in localStorage). */
export function ModeSwitch() {
  const [mode, setMode] = useMode();
  return (
    <div
      role="group"
      aria-label="Mode"
      className="flex overflow-hidden rounded-md border border-slate-600 text-sm"
    >
      {(["beginner", "expert"] as const).map((m) => (
        <button
          key={m}
          type="button"
          aria-pressed={mode === m}
          onClick={() => setMode(m)}
          className={
            mode === m
              ? "bg-emerald-600 px-3 py-1.5 font-semibold text-white"
              : "px-3 py-1.5 text-slate-200 hover:bg-slate-800"
          }
        >
          {m === "beginner" ? "Beginner" : "Expert"}
        </button>
      ))}
    </div>
  );
}

/** "Your name": sent as X-Actor so history shows who did what instead of demo-sre_oncall. */
export function NameBox() {
  const [name, setName] = useActorName();
  const [draft, setDraft] = useState<string | null>(null);
  const value = draft ?? name;
  const save = () => {
    if (draft !== null) setName(draft);
    setDraft(null);
  };
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-slate-200">Your name</span>
      <input
        aria-label="Your name"
        placeholder="e.g. Ariful"
        className="w-32 bg-white px-2 py-1 text-slate-900"
        value={value}
        maxLength={64}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === "Enter") save();
        }}
      />
    </label>
  );
}
