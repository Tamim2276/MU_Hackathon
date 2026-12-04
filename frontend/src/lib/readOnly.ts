import { useSyncExternalStore } from "react";

/**
 * READ-ONLY mode seen by this browser (14C-2): set when the API answers 503 READ_ONLY_MODE (audit
 * store unreachable, remediation refused), cleared when a later write succeeds. /system/status (A8)
 * will feed the same banner from the server side.
 */
let readOnly = false;
const listeners = new Set<() => void>();

function emit() {
  listeners.forEach((l) => l());
}

export function markReadOnly(): void {
  if (!readOnly) {
    readOnly = true;
    emit();
  }
}

export function clearReadOnly(): void {
  if (readOnly) {
    readOnly = false;
    emit();
  }
}

export function isReadOnly(): boolean {
  return readOnly;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useReadOnly(): boolean {
  return useSyncExternalStore(subscribe, isReadOnly, () => false);
}
