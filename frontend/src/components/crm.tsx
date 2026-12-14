"use client";

// Small shared building blocks for the CRM analytics views: KPI tiles,
// rate pills and status badges. Kept separate so the four CRM views stay
// readable and consistent.

import type { ReactNode } from "react";
import type { CrmStatus, CrmTone } from "@/lib/types";
import { Sparkline } from "./charts";
import { cx } from "./ui";

const TONE_TEXT: Record<CrmTone, string> = {
  good: "text-emerald-800",
  warn: "text-amber-800",
  bad: "text-red-700",
};

const TONE_PILL: Record<CrmTone, string> = {
  good: "bg-emerald-50 text-[#14532d] ring-emerald-600/25",
  warn: "bg-amber-50 text-[#713f12] ring-amber-400/40",
  bad: "bg-red-50 text-[#7f1d1d] ring-red-600/25",
};

const TONE_ACCENT: Record<CrmTone, string> = {
  good: "bg-emerald-600",
  warn: "bg-amber-400",
  bad: "bg-red-600",
};

const STATUS_PILL: Record<CrmStatus, string> = {
  healthy: "bg-emerald-50 text-[#14532d] ring-emerald-600/25",
  warning: "bg-amber-50 text-[#713f12] ring-amber-400/40",
  critical: "bg-red-50 text-[#7f1d1d] ring-red-600/25",
  inactive: "bg-slate-100 text-slate-500 ring-slate-400/25",
};

const STATUS_LABEL: Record<CrmStatus, string> = {
  healthy: "Healthy",
  warning: "Warning",
  critical: "Critical",
  inactive: "No sends",
};

/** Grade a percentage against a warning / critical threshold. */
export function toneFor(value: number, warning: number, critical: number): CrmTone {
  if (value >= critical) return "bad";
  if (value >= warning) return "warn";
  return "good";
}

export function KpiCard({
  label,
  value,
  hint,
  tone = "good",
  spark,
  sparkColor,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  tone?: CrmTone;
  spark?: number[];
  sparkColor?: string;
}) {
  return (
    <div className="relative overflow-hidden rounded-xl border border-slate-200/80 bg-white px-4 py-3 shadow-card">
      <span className={cx("absolute inset-x-0 top-0 h-1", TONE_ACCENT[tone])} aria-hidden="true" />
      <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{label}</p>
      <p className={cx("mt-1 text-2xl font-semibold tabular-nums", TONE_TEXT[tone])}>{value}</p>
      {hint && <p className="mt-0.5 text-xs leading-snug text-slate-400">{hint}</p>}
      {spark && spark.length > 1 && (
        <div className="mt-1">
          <Sparkline data={spark} color={sparkColor} />
        </div>
      )}
    </div>
  );
}

export function RatePill({ value, tone, title }: { value: number; tone: CrmTone; title?: string }) {
  return (
    <span
      title={title}
      className={cx("inline-flex items-center rounded-md px-2 py-0.5 text-xs font-semibold tabular-nums ring-1 ring-inset", TONE_PILL[tone])}
    >
      {value}%
    </span>
  );
}

export function StatusPill({ status }: { status: CrmStatus }) {
  return (
    <span className={cx("inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset", STATUS_PILL[status])}>
      {STATUS_LABEL[status]}
    </span>
  );
}

export function MiniStat({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="rounded-lg border border-slate-200 px-3 py-2">
      <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-0.5 font-semibold tabular-nums text-slate-800">{value}</p>
      {hint && <p className="text-[11px] text-slate-500">{hint}</p>}
    </div>
  );
}
