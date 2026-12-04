"use client";

import {
  createContext,
  useContext,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import {
  DEFAULT_ROLE,
  loadRole,
  ROLE_STORAGE_KEY,
  saveRole,
  type RoleId,
} from "@/lib/roles";

type RoleContextValue = { role: RoleId; setRole: (role: RoleId) => void };

const RoleContext = createContext<RoleContextValue>({
  role: DEFAULT_ROLE,
  setRole: () => {},
});

// The saved role lives in localStorage; this tiny store lets React read it safely
// (server render uses the default, the client then switches to the saved value).
const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  const onStorage = (e: StorageEvent) => {
    if (e.key === ROLE_STORAGE_KEY) listener(); // role changed in another tab
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

function setRole(next: RoleId): void {
  saveRole(next);
  listeners.forEach((l) => l());
}

export function RoleProvider({ children }: { children: ReactNode }) {
  const role = useSyncExternalStore(subscribe, loadRole, () => DEFAULT_ROLE);
  return (
    <RoleContext.Provider value={{ role, setRole }}>
      {children}
    </RoleContext.Provider>
  );
}

export function useRole(): RoleContextValue {
  return useContext(RoleContext);
}
