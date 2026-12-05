/**
 * Per-browser preferences for the simple UI (final plan, track 3): Beginner / Expert mode and the
 * user's own name (sent as X-Actor). Stored in localStorage; read through a tiny external store so
 * every component updates at once and the server render uses the defaults.
 */

import { useSyncExternalStore } from "react";

export type Mode = "beginner" | "expert";
export const MODE_KEY = "chabagan.mode";
export const NAME_KEY = "chabagan.actor";
export const DEFAULT_MODE: Mode = "beginner";

const listeners = new Set<() => void>();

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string | null): void {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    // storage blocked: the choice still holds for this page view
  }
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  const onStorage = (e: StorageEvent) => {
    if (e.key === MODE_KEY || e.key === NAME_KEY) listener();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

export function loadMode(): Mode {
  return read(MODE_KEY) === "expert" ? "expert" : DEFAULT_MODE;
}

export function saveMode(mode: Mode): void {
  write(MODE_KEY, mode);
}

/** The name typed in the top bar, trimmed; "" when none. Letters, digits, space, . _ @ - only. */
export function loadActorName(): string {
  return cleanName(read(NAME_KEY) ?? "");
}

export function saveActorName(name: string): void {
  const clean = cleanName(name);
  write(NAME_KEY, clean === "" ? null : clean);
}

export function cleanName(name: string): string {
  return name
    .replace(/[^\p{L}\p{N} ._@-]/gu, "")
    .trim()
    .slice(0, 64);
}

export function useMode(): [Mode, (m: Mode) => void] {
  const mode = useSyncExternalStore(subscribe, loadMode, () => DEFAULT_MODE);
  return [mode, saveMode];
}

export function useActorName(): [string, (n: string) => void] {
  const name = useSyncExternalStore(subscribe, loadActorName, () => "");
  return [name, saveActorName];
}
