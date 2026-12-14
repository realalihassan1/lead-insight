"use client";

// Chart primitives for the CRM analytics views, built on Recharts and
// themed with the ONEXA palette. Every chart is responsive and renders
// inside a fixed-height box so it works in the Next.js app router.

import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { CrmCampaign, CrmTrendDay } from "@/lib/types";

export const CHART_COLORS = {
  brand: "#1d4a80",
  brandLight: "#5a81b6",
  green: "#2f9e52",
  red: "#dc3340",
  yellow: "#f6c51b",
  slate: "#94a3b8",
};

const AXIS = { fontSize: 11, fill: "#64748b" };
const GRID = "#e2e8f0";

function TooltipBox({
  active,
  payload,
  label,
  suffix = "",
}: {
  active?: boolean;
  payload?: { name?: string; value?: number | string; color?: string }[];
  label?: string | number;
  suffix?: string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-lift">
      {label != null && <p className="mb-1 font-semibold text-brand-900">{label}</p>}
      {payload.map((p, i) => (
        <p key={i} className="flex items-center gap-2 text-slate-600">
          <span className="h-2 w-2 rounded-full" style={{ background: p.color }} aria-hidden="true" />
          <span className="capitalize">{p.name}</span>
          <span className="ml-auto font-medium tabular-nums text-slate-800">
            {p.value}
            {suffix}
          </span>
        </p>
      ))}
    </div>
  );
}

function Empty({ height }: { height: number }) {
  return (
    <div className="flex items-center justify-center text-sm text-slate-400" style={{ height }}>
      No data for this period yet.
    </div>
  );
}

/** Sent vs failed per day — the volume trend. */
export function SentTrendChart({ data, height = 240 }: { data: CrmTrendDay[]; height?: number }) {
  if (!data.length) return <Empty height={height} />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
        <defs>
          <linearGradient id="gSent" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={CHART_COLORS.brand} stopOpacity={0.35} />
            <stop offset="100%" stopColor={CHART_COLORS.brand} stopOpacity={0.02} />
          </linearGradient>
          <linearGradient id="gFailed" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={CHART_COLORS.red} stopOpacity={0.3} />
            <stop offset="100%" stopColor={CHART_COLORS.red} stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke={GRID} vertical={false} />
        <XAxis dataKey="label" tick={AXIS} tickLine={false} axisLine={false} minTickGap={24} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} width={40} />
        <Tooltip content={<TooltipBox />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Area type="monotone" dataKey="sent" name="Sent" stroke={CHART_COLORS.brand} strokeWidth={2} fill="url(#gSent)" />
        <Area type="monotone" dataKey="failed" name="Failed" stroke={CHART_COLORS.red} strokeWidth={2} fill="url(#gFailed)" />
      </AreaChart>
    </ResponsiveContainer>
  );
}

/** Bounce rate and spam rate per day — the health trend. */
export function RateTrendChart({ data, height = 240 }: { data: CrmTrendDay[]; height?: number }) {
  if (!data.length) return <Empty height={height} />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke={GRID} vertical={false} />
        <XAxis dataKey="label" tick={AXIS} tickLine={false} axisLine={false} minTickGap={24} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} width={40} unit="%" />
        <Tooltip content={<TooltipBox suffix="%" />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Line type="monotone" dataKey="bounce_rate" name="Bounce rate" stroke={CHART_COLORS.red} strokeWidth={2} dot={false} />
        <Line type="monotone" dataKey="spam_rate" name="Spam rate" stroke={CHART_COLORS.yellow} strokeWidth={2} dot={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

/** Sent volume per campaign — the comparison bar chart. */
export function CampaignBarChart({ data, height = 260 }: { data: CrmCampaign[]; height?: number }) {
  const rows = data
    .filter((c) => c.sent > 0 || c.failed > 0)
    .slice(0, 12)
    .map((c) => ({
      name: (c.name || c.campaign_id).length > 16 ? `${(c.name || c.campaign_id).slice(0, 15)}…` : c.name || c.campaign_id,
      sent: c.sent,
      bounces: c.bounces,
      spam: c.spam_reports,
    }));
  if (!rows.length) return <Empty height={height} />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={rows} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke={GRID} vertical={false} />
        <XAxis dataKey="name" tick={AXIS} tickLine={false} axisLine={false} interval={0} angle={-18} textAnchor="end" height={54} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} width={40} />
        <Tooltip content={<TooltipBox />} cursor={{ fill: "rgba(29,74,128,0.05)" }} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="sent" name="Sent" fill={CHART_COLORS.brand} radius={[3, 3, 0, 0]} />
        <Bar dataKey="bounces" name="Bounces" fill={CHART_COLORS.red} radius={[3, 3, 0, 0]} />
        <Bar dataKey="spam" name="Spam" fill={CHART_COLORS.yellow} radius={[3, 3, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export interface DonutSlice {
  name: string;
  value: number;
  color: string;
}

/** A compact donut for status / outcome breakdowns. */
export function StatusDonut({ data, height = 220 }: { data: DonutSlice[]; height?: number }) {
  const rows = data.filter((d) => d.value > 0);
  if (!rows.length) return <Empty height={height} />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <PieChart>
        <Pie data={rows} dataKey="value" nameKey="name" innerRadius="55%" outerRadius="82%" paddingAngle={2} stroke="none">
          {rows.map((d) => (
            <Cell key={d.name} fill={d.color} />
          ))}
        </Pie>
        <Tooltip content={<TooltipBox />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
      </PieChart>
    </ResponsiveContainer>
  );
}

/** Tiny inline sparkline for KPI cards. */
export function Sparkline({ data, color = CHART_COLORS.brand, height = 40 }: { data: number[]; color?: string; height?: number }) {
  if (data.length < 2) return <div style={{ height }} />;
  const rows = data.map((v, i) => ({ i, v }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={rows} margin={{ top: 2, right: 0, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id={`spark-${color.replace("#", "")}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={0.35} />
            <stop offset="100%" stopColor={color} stopOpacity={0} />
          </linearGradient>
        </defs>
        <Area type="monotone" dataKey="v" stroke={color} strokeWidth={1.5} fill={`url(#spark-${color.replace("#", "")})`} />
      </AreaChart>
    </ResponsiveContainer>
  );
}
