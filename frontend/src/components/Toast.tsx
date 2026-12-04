"use client";

import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { ApiError } from "@/api/client";

export type ToastItem = {
  id: number;
  title: string;
  message: string;
  detail: string;
};

type ToastContextValue = {
  showError: (err: unknown) => void;
  dismiss: (id: number) => void;
};

const ToastContext = createContext<ToastContextValue>({
  showError: () => {},
  dismiss: () => {},
});

/** Turn anything thrown into what the operator should read: code, message and what to do next. */
export function describeError(err: unknown): Omit<ToastItem, "id"> {
  if (err instanceof ApiError) {
    return {
      title: `${err.code} (${err.status || "no response"})`,
      message: err.message,
      detail: err.detail,
    };
  }
  if (err instanceof Error)
    return { title: "Error", message: err.message, detail: "" };
  return { title: "Error", message: String(err), detail: "" };
}

let nextId = 1;

export function ToastProvider({
  children,
  autoDismissMs = 10000,
}: {
  children: ReactNode;
  autoDismissMs?: number;
}) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const dismiss = useCallback(
    (id: number) => setItems((all) => all.filter((t) => t.id !== id)),
    [],
  );

  const showError = useCallback(
    (err: unknown) => {
      const id = nextId++;
      setItems((all) => [...all.slice(-3), { id, ...describeError(err) }]); // keep at most 4
      if (autoDismissMs > 0) setTimeout(() => dismiss(id), autoDismissMs);
    },
    [autoDismissMs, dismiss],
  );

  const value = useMemo(() => ({ showError, dismiss }), [showError, dismiss]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="fixed right-4 bottom-4 z-50 flex w-96 flex-col gap-2">
        {items.map((t) => (
          <div
            key={t.id}
            role="alert"
            className="rounded border border-red-300 bg-white p-3 shadow-lg"
          >
            <div className="flex items-start justify-between gap-2">
              <span className="font-mono text-sm font-semibold text-red-700">
                {t.title}
              </span>
              <button
                type="button"
                aria-label="Dismiss"
                className="text-slate-400 hover:text-slate-700"
                onClick={() => dismiss(t.id)}
              >
                ×
              </button>
            </div>
            <p className="mt-1 text-sm">{t.message}</p>
            {t.detail && (
              <p className="mt-1 text-xs text-slate-600">{t.detail}</p>
            )}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  return useContext(ToastContext);
}
