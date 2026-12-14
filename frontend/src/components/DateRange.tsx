"use client";

// From / To date filter with quick presets, used by the CRM reporting
// views. Values are plain YYYY-MM-DD strings; an empty string means
// "no bound" (all time / up to today).

import { cx, inputCls } from "./ui";

export interface DateRangeValue {
  from: string;
  to: string;
}

function iso(d: Date) {
  return d.toISOString().slice(0, 10);
}

function daysAgo(n: number) {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() - n);
  return iso(d);
}

export function presetRange(key: string): DateRangeValue {
  const today = iso(new Date());
  switch (key) {
    case "today":
      return { from: today, to: today };
    case "7d":
      return { from: daysAgo(6), to: today };
    case "30d":
      return { from: daysAgo(29), to: today };
    case "month": {
      const d = new Date();
      return { from: `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-01`, to: today };
    }
    case "all":
    default:
      return { from: "", to: "" };
  }
}

const PRESETS: { key: string; label: string }[] = [
  { key: "today", label: "Today" },
  { key: "7d", label: "Last 7 days" },
  { key: "30d", label: "Last 30 days" },
  { key: "month", label: "This month" },
  { key: "all", label: "All time" },
];

export function DateRange({
  value,
  onChange,
  presets = true,
  className,
}: {
  value: DateRangeValue;
  onChange: (v: DateRangeValue) => void;
  presets?: boolean;
  className?: string;
}) {
  const active = PRESETS.find((p) => {
    const r = presetRange(p.key);
    return r.from === value.from && r.to === value.to;
  })?.key;

  return (
    <div className={cx("flex flex-wrap items-end gap-3", className)}>
      <label className="text-sm">
        <span className="mb-1 block text-xs font-medium text-slate-500">From</span>
        <input
          type="date"
          value={value.from}
          max={value.to || undefined}
          onChange={(e) => onChange({ ...value, from: e.target.value })}
          className={cx(inputCls, "w-40")}
        />
      </label>
      <label className="text-sm">
        <span className="mb-1 block text-xs font-medium text-slate-500">To</span>
        <input
          type="date"
          value={value.to}
          min={value.from || undefined}
          onChange={(e) => onChange({ ...value, to: e.target.value })}
          className={cx(inputCls, "w-40")}
        />
      </label>
      {presets && (
        <div className="flex flex-wrap gap-1.5">
          {PRESETS.map((p) => (
            <button
              key={p.key}
              type="button"
              onClick={() => onChange(presetRange(p.key))}
              className={cx(
                "rounded-lg px-2.5 py-1.5 text-xs font-medium ring-1 ring-inset transition",
                active === p.key
                  ? "bg-brand-700 text-white ring-brand-700"
                  : "bg-white text-slate-600 ring-slate-300 hover:bg-brand-50 hover:text-brand-800",
              )}
            >
              {p.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
