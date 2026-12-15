"use client";

import { useEffect } from "react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { createPortal } from "react-dom";
import { TriBar } from "./brand";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

type Variant = "primary" | "secondary" | "danger" | "ghost" | "success";

const variants: Record<Variant, string> = {
  primary: "bg-brand-700 text-white hover:bg-brand-800 focus-visible:ring-brand-400 disabled:bg-brand-700/45",
  secondary: "bg-white text-brand-800 ring-1 ring-inset ring-slate-300 hover:bg-brand-50 hover:ring-brand-300 disabled:text-slate-400 disabled:hover:bg-white",
  danger: "bg-red-600 text-white hover:bg-red-700 focus-visible:ring-red-600/50 disabled:bg-red-600/45",
  success: "bg-emerald-600 text-white hover:bg-emerald-800 focus-visible:ring-emerald-600/50 disabled:bg-emerald-600/45",
  ghost: "text-slate-600 hover:bg-slate-100 hover:text-brand-800 disabled:text-slate-400",
};

export function Button({
  variant = "primary",
  loading,
  className,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; loading?: boolean }) {
  return (
    <button
      {...props}
      disabled={props.disabled || loading}
      className={cx(
        "workspace-button inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold shadow-sm transition focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-1 active:translate-y-px disabled:cursor-not-allowed disabled:active:translate-y-0",
        variants[variant],
        className,
      )}
    >
      {loading && <Spinner className="h-4 w-4" />}
      {children}
    </button>
  );
}

export function Spinner({ className }: { className?: string }) {
  return (
    <svg className={cx("animate-spin", className || "h-5 w-5")} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z" />
    </svg>
  );
}

export function Card({
  title,
  description,
  actions,
  children,
  className,
}: {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <section className={cx("workspace-card rounded-2xl border border-slate-200/80 bg-white shadow-card", className)}>
      {(title || actions) && (
        <header className="workspace-card-header flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <div className="min-w-0">
            {title && <h2 className="workspace-card-title text-[15px] font-semibold text-brand-900">{title}</h2>}
            {description && <p className="workspace-card-description mt-0.5 text-sm text-slate-500">{description}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className="workspace-card-content p-5">{children}</div>
    </section>
  );
}

type Tone = "info" | "success" | "warning" | "error";

const tones: Record<Tone, string> = {
  info: "border-brand-100 border-l-brand-500 bg-brand-50 text-brand-900",
  success: "border-emerald-600/25 border-l-emerald-600 bg-emerald-50 text-[#14532d]",
  warning: "border-amber-400/40 border-l-amber-400 bg-amber-50 text-[#713f12]",
  error: "border-red-200/25 border-l-red-600 bg-red-50 text-[#7f1d1d]",
};

export function Alert({
  tone = "info",
  title,
  children,
  onClose,
}: {
  tone?: Tone;
  title?: ReactNode;
  children?: ReactNode;
  onClose?: () => void;
}) {
  return (
    <div role={tone === "error" ? "alert" : "status"} className={cx("flex gap-3 rounded-lg border border-l-4 px-4 py-3 text-sm", tones[tone])}>
      <div className="min-w-0 flex-1">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className={cx(title ? "mt-1" : "", "break-words")}>{children}</div>}
      </div>
      {onClose && (
        <button onClick={onClose} className="shrink-0 opacity-60 hover:opacity-100" aria-label="Dismiss">
          ✕
        </button>
      )}
    </div>
  );
}

const statusColors: Record<string, string> = {
  RUNNING: "bg-sky-50 text-sky-700 ring-sky-600/20",
  QUEUED: "bg-amber-50 text-amber-700 ring-amber-600/20",
  PREPARING: "bg-sky-50 text-sky-700 ring-sky-600/20",
  COMPLETED: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  COMPLETED_WITH_ERRORS: "bg-amber-50 text-amber-700 ring-amber-600/20",
  QUALIFIED: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  READY: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  REVIEW: "bg-amber-50 text-amber-700 ring-amber-600/20",
  REJECTED: "bg-rose-50 text-rose-700 ring-rose-600/20",
  NEW: "bg-slate-50 text-slate-600 ring-slate-500/20",
  DISCARDED: "bg-slate-100 text-slate-500 ring-slate-500/20",
  SENT: "bg-indigo-50 text-indigo-700 ring-indigo-600/20",
  VALID: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  VERIFIED: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  INVALID: "bg-rose-50 text-rose-700 ring-rose-600/20",
  UNKNOWN: "bg-slate-50 text-slate-600 ring-slate-500/20",
  "DRY RUN": "bg-sky-50 text-sky-700 ring-sky-600/20",
  ELIGIBLE: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  "NOT ELIGIBLE": "bg-slate-50 text-slate-600 ring-slate-500/20",
  succeeded: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  running: "bg-sky-50 text-sky-700 ring-sky-600/20",
  queued: "bg-slate-50 text-slate-600 ring-slate-500/20",
  failed: "bg-rose-50 text-rose-700 ring-rose-600/20",
  // Draft states
  DRAFT: "bg-slate-50 text-slate-600 ring-slate-500/20",
  AWAITING_REVIEW: "bg-amber-50 text-amber-700 ring-amber-600/20",
  APPROVED: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  SENDING: "bg-sky-50 text-sky-700 ring-sky-600/20",
  FAILED: "bg-rose-50 text-rose-700 ring-rose-600/20",
  CANCELLED: "bg-slate-100 text-slate-500 ring-slate-500/20",
  // Plain-language draft states (components/drafts.tsx STATUS_LABELS)
  "Needs attention": "bg-amber-50 text-amber-700 ring-amber-600/20",
  "Ready to send": "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  Sending: "bg-sky-50 text-sky-700 ring-sky-600/20",
  Sent: "bg-indigo-50 text-indigo-700 ring-indigo-600/20",
  Failed: "bg-rose-50 text-rose-700 ring-rose-600/20",
  Cancelled: "bg-slate-100 text-slate-500 ring-slate-500/20",
  // Website relevance decisions
  Relevant: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  "Not relevant": "bg-rose-50 text-rose-700 ring-rose-600/20",
  "Insufficient information": "bg-amber-50 text-amber-700 ring-amber-600/20",
  // Contact / account states
  "NEW CONTACT": "bg-sky-50 text-sky-700 ring-sky-600/20",
  "PREVIOUSLY CONTACTED": "bg-amber-50 text-amber-700 ring-amber-600/20",
  "NEW ACCOUNT": "bg-violet-50 text-violet-700 ring-violet-600/20",
  "EXISTING ACCOUNT": "bg-slate-50 text-slate-600 ring-slate-500/20",
  ready: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  untested: "bg-amber-50 text-amber-700 ring-amber-600/20",
  error: "bg-rose-50 text-rose-700 ring-rose-600/20",
  cooldown: "bg-amber-50 text-amber-700 ring-amber-600/20",
  limit_reached: "bg-amber-50 text-amber-700 ring-amber-600/20",
  inactive: "bg-slate-100 text-slate-500 ring-slate-500/20",
  // Prospect fit
  customer: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  partner: "bg-sky-50 text-sky-700 ring-sky-600/20",
  competitor: "bg-rose-50 text-rose-700 ring-rose-600/20",
  uncertain: "bg-slate-50 text-slate-600 ring-slate-500/20",
};

export function Badge({ value, title }: { value: string | null | undefined; title?: string }) {
  const v = value || "—";
  const key = v.startsWith("FAILED") ? "REJECTED" : v;
  return (
    <span
      title={title}
      className={cx(
        "inline-flex max-w-[16rem] items-center truncate rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset",
        statusColors[key] || "bg-slate-50 text-slate-600 ring-slate-500/20",
      )}
    >
      {v}
    </span>
  );
}

export function ScoreBar({ score }: { score: number | null | undefined }) {
  const s = Math.max(0, Math.min(100, Number(score || 0)));
  const color = s >= 80 ? "bg-emerald-600" : s >= 40 ? "bg-amber-400" : "bg-red-600";
  return (
    <div className="flex items-center gap-2">
      <span className="w-7 text-right tabular-nums text-sm font-medium text-slate-700">{s}</span>
      <div className="h-1.5 w-16 rounded-full bg-slate-100">
        <div className={cx("h-1.5 rounded-full", color)} style={{ width: `${s}%` }} />
      </div>
    </div>
  );
}

export function ProgressBar({ current, total }: { current: number; total: number }) {
  const pct = total > 0 ? Math.round((current / total) * 100) : 0;
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
      <div
        className={cx("h-2 rounded-full bg-gradient-to-r from-emerald-600 to-amber-400 transition-all", total === 0 && "w-1/3 animate-pulse")}
        style={total > 0 ? { width: `${pct}%` } : undefined}
      />
    </div>
  );
}

export function Metric({
  label,
  value,
  hint,
  tone,
  accentColor,
}: {
  label: string;
  value: ReactNode;
  hint?: string;
  tone?: "default" | "good" | "warn" | "bad";
  /** Tailwind bg class for the top accent strip when tone is default. */
  accentColor?: string;
}) {
  const toneCls =
    tone === "good"
      ? "text-emerald-800"
      : tone === "warn"
        ? "text-amber-800"
        : tone === "bad"
          ? "text-red-700"
          : "text-brand-900";

  const accent =
    tone === "good"
      ? "bg-emerald-600"
      : tone === "warn"
        ? "bg-amber-400"
        : tone === "bad"
          ? "bg-red-600"
          : accentColor || "bg-brand-600";

  return (
    <div className="relative flex h-full w-full flex-col overflow-hidden rounded-xl border border-slate-200/80 bg-white px-4 py-4 text-center shadow-card">
      <span
        className={cx("absolute inset-x-0 top-0 h-1", accent)}
        aria-hidden="true"
      />

      <p className=" flex h-8 items-center justify-center text-center text-[13px] font-semibold uppercase leading-4 tracking-wider text-slate-500">
  <span className=" whitespace-normal">{label}</span>
</p>

      <p className={cx("mt-1 text-2xl font-semibold tabular-nums", toneCls)}>
        {value}
      </p>

      {hint && (
        <p className="mt-0.5 text-xs leading-snug text-slate-400">{hint}</p>
      )}
    </div>
  );
}

export function Field({ label, hint, children, htmlFor }: { label: string; hint?: ReactNode; children: ReactNode; htmlFor?: string }) {
  return (
    <div>
      <label htmlFor={htmlFor} className="mb-1 block text-sm font-medium text-brand-900">
        {label}
      </label>
      {children}
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
    </div>
  );
}

export const inputCls =
  "block w-full rounded-lg border-0 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm ring-1 ring-inset ring-slate-300 transition placeholder:text-slate-400 hover:ring-slate-400 focus:outline-none focus:ring-2 focus:ring-inset focus:ring-brand-500 disabled:bg-slate-50 disabled:text-slate-400";

export function Toggle({ checked, onChange, label, id }: { checked: boolean; onChange: (v: boolean) => void; label: ReactNode; id?: string }) {
  return (
    <label htmlFor={id} className="flex cursor-pointer select-none items-center gap-3">
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className={cx("relative inline-flex h-6 w-11 shrink-0 rounded-full transition", checked ? "bg-emerald-600" : "bg-slate-300")}
      >
        <span className={cx("absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition", checked ? "left-[22px]" : "left-0.5")} />
      </button>
      <span className="text-sm font-medium text-brand-900">{label}</span>
    </label>
  );
}

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-heading workspace-page-heading mb-7 flex min-w-0 flex-wrap items-end justify-between gap-4">
      <div className="min-w-0 flex-1">
        <h1 className="workspace-page-title mt-1 text-2xl font-semibold tracking-tight text-brand-900 sm:text-[28px]">{title}</h1>
        {description && <p className="workspace-page-description mt-2 max-w-3xl text-sm leading-6 text-slate-500">{description}</p>}
      </div>
      {actions && <div className="flex max-w-full flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

/**
 * Numbered progress rail for the lead-to-campaign workflow. Steps before the
 * current one are marked done, the current one is highlighted, and later ones
 * stay muted so the user always knows where they are.
 */
export function Stepper({
  steps,
  current,
  className,
}: {
  steps: string[];
  /** 1-based index of the active step. */
  current: number;
  className?: string;
}) {
  return (
    <ol
      className={cx("flex flex-wrap items-center gap-x-2 gap-y-2 text-sm", className)}
      aria-label="Workflow progress"
      data-testid="workflow-stepper"
    >
      {steps.map((label, i) => {
        const n = i + 1;
        const done = n < current;
        const active = n === current;
        return (
          <li key={label} className="flex items-center gap-2" aria-current={active ? "step" : undefined}>
            <span
              className={cx(
                "flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ring-1 ring-inset",
                done && "bg-emerald-600/15 text-emerald-700 ring-emerald-600/30",
                active && "bg-brand-700 text-white ring-brand-700",
                !done && !active && "bg-slate-50 text-slate-400 ring-slate-200",
              )}
              aria-hidden="true"
            >
              {done ? "✓" : n}
            </span>
            <span
              className={cx(
                "whitespace-nowrap font-medium",
                active ? "text-brand-900" : done ? "text-emerald-700" : "text-slate-400",
              )}
            >
              {label}
            </span>
            {n < steps.length && (
              <span className="mx-1 hidden h-px w-6 bg-slate-200 sm:block" aria-hidden="true" />
            )}
          </li>
        );
      })}
    </ol>
  );
}

export function Modal({
  open,
  title,
  children,
  onClose,
  footer,
  size = "md",
}: {
  open: boolean;
  title: string;
  children: ReactNode;
  onClose: () => void;
  footer?: ReactNode;
  size?: "md" | "xl";
}) {
  const portalTarget = typeof document !== "undefined" ? document.body : null;
  useEffect(() => {
    if (!open) return;
    const previousOverflow = document.body.style.overflow;
    const previousHtmlOverflow = document.documentElement.style.overflow;
    const previousPaddingRight = document.body.style.paddingRight;
    const scrollbarWidth = window.innerWidth - document.documentElement.clientWidth;
    document.body.classList.add("popup-open");
    document.body.style.overflow = "hidden";
    document.documentElement.style.overflow = "hidden";
    if (scrollbarWidth > 0) document.body.style.paddingRight = `${scrollbarWidth}px`;
    return () => {
      document.body.style.overflow = previousOverflow;
      document.documentElement.style.overflow = previousHtmlOverflow;
      document.body.style.paddingRight = previousPaddingRight;
      document.body.classList.remove("popup-open");
    };
  }, [open]);

  if (!open || !portalTarget) return null;
  return createPortal((
    <div
      data-popup-overlay="modal"
      className="fixed inset-0 z-[1000] flex items-center justify-center overflow-hidden overscroll-contain bg-brand-950/50 p-3 backdrop-blur-[2px] sm:p-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        data-popup-modal
        aria-modal="true"
        aria-label={title}
        className={cx(
          "flex max-h-[90vh] max-h-[90dvh] w-full max-w-[90vw] min-h-0 flex-col overflow-hidden overscroll-contain rounded-2xl bg-white shadow-lift",
          size === "xl" ? "max-w-6xl" : "max-w-lg",
        )}
        onClick={(e) => e.stopPropagation()}
      >
        <TriBar className="rounded-none" />
        <div className="shrink-0 border-b border-slate-100 px-5 py-4">
          <h3 className="text-base font-semibold text-brand-900">{title}</h3>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 py-4 text-sm text-slate-700">{children}</div>
        {footer && <div className="shrink-0 border-t border-slate-100 bg-slate-50/70 px-5 py-3"><div className="flex justify-end gap-2">{footer}</div></div>}
      </div>
    </div>
  ), portalTarget);
}

/**
 * Lightweight tab strip for progressive disclosure: secondary panels live in
 * their own tab instead of cluttering the primary view.
 */
export function Tabs({
  tabs,
  active,
  onChange,
  className,
}: {
  tabs: { id: string; label: ReactNode; badge?: ReactNode }[];
  active: string;
  onChange: (id: string) => void;
  className?: string;
}) {
  return (
    <div role="tablist" className={cx("flex flex-wrap gap-1 border-b border-slate-200", className)}>
      {tabs.map((t) => {
        const on = t.id === active;
        return (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={on}
            onClick={() => onChange(t.id)}
            className={cx(
              "-mb-px inline-flex items-center gap-2 border-b-2 px-3 py-2 text-sm font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-400",
              on ? "border-emerald-600 text-brand-900" : "border-transparent text-slate-500 hover:border-slate-300 hover:text-brand-800",
            )}
          >
            {t.label}
            {t.badge != null && <span className="rounded-full bg-slate-100 px-1.5 text-xs font-semibold text-slate-600">{t.badge}</span>}
          </button>
        );
      })}
    </div>
  );
}

/** Hover/focus tooltip for short hints. No dependencies. */
export function Tooltip({
  label,
  children,
  side = "top",
  className,
}: {
  label: ReactNode;
  children: ReactNode;
  side?: "top" | "bottom";
  className?: string;
}) {
  return (
    <span className={cx("group/tt relative inline-flex", className)}>
      {children}
      <span
        role="tooltip"
        className={cx(
          "pointer-events-none absolute left-1/2 z-30 hidden w-max max-w-[16rem] -translate-x-1/2 rounded-md bg-brand-950 px-2 py-1 text-center text-xs font-medium leading-snug text-white shadow-lg group-hover/tt:block group-focus-within/tt:block",
          side === "top" ? "bottom-full mb-1.5" : "top-full mt-1.5",
        )}
      >
        {label}
      </span>
    </span>
  );
}

/** Right-hand drawer for details-on-demand (progressive disclosure). */
export function Drawer({
  open,
  title,
  children,
  onClose,
  footer,
  width = "md",
}: {
  open: boolean;
  title: ReactNode;
  children: ReactNode;
  onClose: () => void;
  footer?: ReactNode;
  width?: "md" | "lg" | "xl";
}) {
  useEffect(() => {
    if (!open) return;
    const previousOverflow = document.body.style.overflow;
    const previousHtmlOverflow = document.documentElement.style.overflow;
    const previousPaddingRight = document.body.style.paddingRight;
    const scrollbarWidth = window.innerWidth - document.documentElement.clientWidth;
    document.body.classList.add("popup-open");
    document.body.style.overflow = "hidden";
    document.documentElement.style.overflow = "hidden";
    if (scrollbarWidth > 0) document.body.style.paddingRight = `${scrollbarWidth}px`;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = previousOverflow;
      document.documentElement.style.overflow = previousHtmlOverflow;
      document.body.style.paddingRight = previousPaddingRight;
      document.body.classList.remove("popup-open");
    };
  }, [open, onClose]);

  if (!open) return null;
  const w = width === "xl" ? "max-w-3xl" : width === "lg" ? "max-w-2xl" : "max-w-xl";
  const portalTarget = typeof document !== "undefined" ? document.body : null;
  if (!portalTarget) return null;
  return createPortal((
    <div data-popup-overlay="drawer" className="fixed inset-0 z-[1000] flex items-stretch justify-end overflow-hidden overscroll-contain bg-brand-950/40 backdrop-blur-[2px]" onClick={onClose}>
      <aside
        role="dialog"
        data-popup-drawer
        aria-modal="true"
        aria-label={typeof title === "string" ? title : "Details"}
        className={cx("flex h-full max-h-screen min-h-0 w-full flex-col overflow-hidden overscroll-contain bg-white shadow-lift", w)}
        onClick={(e) => e.stopPropagation()}
      >
        <TriBar className="rounded-none" />
        <div className="shrink-0 flex items-start justify-between gap-4 border-b border-slate-100 px-5 py-4">
          <h3 className="text-base font-semibold text-brand-900">{title}</h3>
          <button onClick={onClose} className="rounded p-1 text-slate-500 hover:bg-slate-100" aria-label="Close">
            ✕
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 py-4 text-sm text-slate-700">{children}</div>
        {footer && <div className="shrink-0 border-t border-slate-100 bg-slate-50/70 px-5 py-3"><div className="flex justify-end gap-2">{footer}</div></div>}
      </aside>
    </div>
  ), portalTarget);
}
