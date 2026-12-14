"use client";

// Month calendar for the campaign archive. Days with activity are
// clickable and tinted by their deliverability status; empty days are
// dimmed. Monday is the first column, matching the backend's
// `first_weekday` (Monday = 0).

import type { CrmCalendarDay, CrmStatus } from "@/lib/types";
import { cx } from "./ui";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const STATUS_DOT: Record<CrmStatus, string> = {
  healthy: "bg-emerald-600",
  warning: "bg-amber-400",
  critical: "bg-red-600",
  inactive: "bg-slate-300",
};

const STATUS_CELL: Record<CrmStatus, string> = {
  healthy: "border-emerald-600/30 bg-emerald-50 hover:border-emerald-600",
  warning: "border-amber-400/40 bg-amber-50 hover:border-amber-400",
  critical: "border-red-200/30 bg-red-50 hover:border-red-200",
  inactive: "border-slate-200 bg-white hover:border-brand-300",
};

export function Calendar({
  year,
  month,
  days,
  selected,
  onSelect,
  onMonthChange,
}: {
  year: number;
  month: number;
  days: CrmCalendarDay[];
  selected?: string | null;
  onSelect: (date: string) => void;
  onMonthChange: (year: number, month: number) => void;
}) {
  const byDate = new Map(days.map((d) => [d.date, d]));
  const first = new Date(Date.UTC(year, month - 1, 1));
  const firstWeekday = (first.getUTCDay() + 6) % 7; // Monday = 0
  const daysInMonth = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const today = new Date().toISOString().slice(0, 10);

  const cells: (number | null)[] = [
    ...Array.from({ length: firstWeekday }, () => null),
    ...Array.from({ length: daysInMonth }, (_, i) => i + 1),
  ];
  while (cells.length % 7 !== 0) cells.push(null);

  const shift = (delta: number) => {
    const d = new Date(Date.UTC(year, month - 1 + delta, 1));
    onMonthChange(d.getUTCFullYear(), d.getUTCMonth() + 1);
  };

  const monthLabel = first.toLocaleString("en-US", { month: "long", year: "numeric", timeZone: "UTC" });

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <button
          type="button"
          onClick={() => shift(-1)}
          className="rounded-lg px-2.5 py-1.5 text-sm font-medium text-slate-600 ring-1 ring-inset ring-slate-300 transition hover:bg-brand-50 hover:text-brand-800"
          aria-label="Previous month"
        >
          ←
        </button>
        <p className="text-sm font-semibold text-brand-900">{monthLabel}</p>
        <button
          type="button"
          onClick={() => shift(1)}
          className="rounded-lg px-2.5 py-1.5 text-sm font-medium text-slate-600 ring-1 ring-inset ring-slate-300 transition hover:bg-brand-50 hover:text-brand-800"
          aria-label="Next month"
        >
          →
        </button>
      </div>

      <div className="grid grid-cols-7 gap-1 text-center">
        {WEEKDAYS.map((w) => (
          <div key={w} className="pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            {w}
          </div>
        ))}
        {cells.map((day, i) => {
          if (day === null) return <div key={`b${i}`} />;
          const date = `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
          const info = byDate.get(date);
          const status: CrmStatus = info?.status || "inactive";
          const isSelected = selected === date;
          const isToday = date === today;
          return (
            <button
              key={date}
              type="button"
              onClick={() => onSelect(date)}
              title={info ? `${info.sent} sent · ${info.bounces} bounces · ${info.spam_reports} spam` : "No activity"}
              className={cx(
                "relative flex h-16 flex-col items-start rounded-lg border p-1.5 text-left transition",
                STATUS_CELL[status],
                isSelected && "ring-2 ring-brand-500 ring-offset-1",
                !info && "opacity-60",
              )}
            >
              <span className={cx("text-xs font-semibold", isToday ? "text-brand-700" : "text-slate-600")}>{day}</span>
              {info && (
                <>
                  <span className="mt-auto flex items-center gap-1">
                    <span className={cx("h-1.5 w-1.5 rounded-full", STATUS_DOT[status])} aria-hidden="true" />
                    <span className="text-[11px] font-medium tabular-nums text-slate-700">{info.sent}</span>
                  </span>
                  {info.campaigns > 0 && (
                    <span className="text-[10px] text-slate-500">
                      {info.campaigns} campaign{info.campaigns === 1 ? "" : "s"}
                    </span>
                  )}
                </>
              )}
            </button>
          );
        })}
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-3 text-[11px] text-slate-500">
        <Legend color="bg-emerald-600" label="Healthy" />
        <Legend color="bg-amber-400" label="Warning" />
        <Legend color="bg-red-600" label="Critical" />
        <Legend color="bg-slate-300" label="No activity" />
      </div>
    </div>
  );
}

function Legend({ color, label }: { color: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={cx("h-2 w-2 rounded-full", color)} aria-hidden="true" />
      {label}
    </span>
  );
}
