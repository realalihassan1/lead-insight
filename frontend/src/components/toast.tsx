"use client";

// Lightweight toast notifications. Purely presentational feedback: a toast is
// only ever raised *after* the real operation has resolved, so it can never
// claim success for something that did not happen.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { cx } from "./ui";

type ToastTone = "info" | "success" | "warning" | "error";

interface ToastItem {
  id: number;
  tone: ToastTone;
  title?: string;
  message: ReactNode;
  duration: number;
}

interface ToastApi {
  toast: (t: { tone?: ToastTone; title?: string; message: ReactNode; duration?: number }) => number;
  success: (message: ReactNode, title?: string) => number;
  error: (message: ReactNode, title?: string) => number;
  warning: (message: ReactNode, title?: string) => number;
  info: (message: ReactNode, title?: string) => number;
  dismiss: (id: number) => void;
}

const Ctx = createContext<ToastApi | null>(null);

const TONES: Record<ToastTone, { ring: string; bar: string; icon: string }> = {
  info: { ring: "ring-brand-200", bar: "bg-brand-500", icon: "i" },
  success: { ring: "ring-emerald-600/30", bar: "bg-emerald-600", icon: "✓" },
  warning: { ring: "ring-amber-400/40", bar: "bg-amber-400", icon: "!" },
  error: { ring: "ring-red-600/30", bar: "bg-red-600", icon: "✕" },
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const idRef = useRef(0);

  const dismiss = useCallback((id: number) => {
    setItems((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const toast = useCallback<ToastApi["toast"]>(({ tone = "info", title, message, duration = 4200 }) => {
    const id = ++idRef.current;
    // Keep at most four on screen; drop the oldest.
    setItems((prev) => [...prev.slice(-3), { id, tone, title, message, duration }]);
    return id;
  }, []);

  const api = useMemo<ToastApi>(
    () => ({
      toast,
      success: (message, title) => toast({ tone: "success", message, title }),
      error: (message, title) => toast({ tone: "error", message, title, duration: 6000 }),
      warning: (message, title) => toast({ tone: "warning", message, title, duration: 6000 }),
      info: (message, title) => toast({ tone: "info", message, title }),
      dismiss,
    }),
    [toast, dismiss],
  );

  return (
    <Ctx.Provider value={api}>
      {children}
      <ToastViewport items={items} onDismiss={dismiss} />
    </Ctx.Provider>
  );
}

export function useToast(): ToastApi {
  const v = useContext(Ctx);
  if (!v) throw new Error("useToast must be used inside <ToastProvider>");
  return v;
}

function ToastViewport({ items, onDismiss }: { items: ToastItem[]; onDismiss: (id: number) => void }) {
  return (
    <div
      aria-live="polite"
      aria-atomic="false"
      className="pointer-events-none fixed bottom-4 right-4 z-[70] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2"
    >
      {items.map((t) => (
        <ToastCard key={t.id} item={t} onDismiss={onDismiss} />
      ))}
    </div>
  );
}

function ToastCard({ item, onDismiss }: { item: ToastItem; onDismiss: (id: number) => void }) {
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setLeaving(true), item.duration);
    return () => clearTimeout(timer);
  }, [item.duration]);

  useEffect(() => {
    if (!leaving) return;
    const timer = setTimeout(() => onDismiss(item.id), 220);
    return () => clearTimeout(timer);
  }, [leaving, item.id, onDismiss]);

  const tone = TONES[item.tone];
  return (
    <div
      role={item.tone === "error" ? "alert" : "status"}
      className={cx(
        "pointer-events-auto relative overflow-hidden rounded-xl bg-white px-4 py-3 shadow-lift ring-1 transition duration-base ease-standard",
        tone.ring,
        leaving ? "translate-y-2 opacity-0" : "animate-fade-up",
      )}
    >
      <span className={cx("absolute inset-y-0 left-0 w-1", tone.bar)} aria-hidden="true" />
      <div className="flex items-start gap-3 pl-1">
        <span
          className={cx("mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-bold text-white", tone.bar)}
          aria-hidden="true"
        >
          {tone.icon}
        </span>
        <div className="min-w-0 flex-1">
          {item.title && <p className="text-sm font-semibold text-brand-900">{item.title}</p>}
          <p className="break-words text-sm text-slate-600">{item.message}</p>
        </div>
        <button
          onClick={() => onDismiss(item.id)}
          className="shrink-0 rounded p-0.5 text-slate-400 transition duration-fast ease-standard hover:bg-slate-100 hover:text-slate-600"
          aria-label="Dismiss"
        >
          ✕
        </button>
      </div>
    </div>
  );
}
