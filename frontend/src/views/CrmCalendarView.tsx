"use client";

// Module 3 — Active Campaigns & Calendar Archive.
// Top: campaigns with activity in the last 24 hours.
// Bottom: an interactive month calendar; clicking a day shows that day's
// campaigns, totals and send log.

import { useCallback, useEffect, useState } from "react";
import { Calendar } from "@/components/Calendar";
import { KpiCard, MiniStat, RatePill, StatusPill } from "@/components/crm";
import { Alert, Badge, Button, Card, PageHeader, Spinner } from "@/components/ui";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { CrmActive, CrmCalendar, CrmDayDetail } from "@/lib/types";
import { formatDate } from "@/lib/format";

export default function CrmCalendarView() {
  const { dataVersion } = useAppState();
  const now = new Date();
  const [year, setYear] = useState(now.getUTCFullYear());
  const [month, setMonth] = useState(now.getUTCMonth() + 1);
  const [cal, setCal] = useState<CrmCalendar | null>(null);
  const [active, setActive] = useState<CrmActive | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<CrmDayDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [c, a] = await Promise.all([api.crmCalendar(year, month), api.crmActive(24)]);
      setCal(c);
      setActive(a);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [year, month]);

  useEffect(() => {
    load();
  }, [load, dataVersion]);

  const openDay = useCallback(async (date: string) => {
    setSelected(date);
    setDetailLoading(true);
    try {
      setDetail(await api.crmDay(date));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
      setDetail(null);
    } finally {
      setDetailLoading(false);
    }
  }, []);

  return (
    <>
      <PageHeader
        title="Active & Archive"
        description="Campaigns that sent in the last 24 hours, plus a calendar archive of every past sending day."
        actions={
          <Button variant="secondary" onClick={load} loading={loading}>
            Refresh
          </Button>
        }
      />

      {error && (
        <div className="mb-6">
          <Alert tone="error" title="Could not load calendar">
            {error}
          </Alert>
        </div>
      )}

      <Card
        className="mb-6"
        title="Active in the last 24 hours"
        description={active ? `Since ${formatDate(active.since)}` : undefined}
      >
        {!active ? (
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <Spinner className="h-4 w-4" /> Loading…
          </div>
        ) : active.campaigns.length === 0 ? (
          <p className="text-sm text-slate-500">No campaigns have sent in the last 24 hours.</p>
        ) : (
          <>
            <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <KpiCard label="Active campaigns" value={active.summary.campaigns} />
              <KpiCard label="Sent (24h)" value={active.summary.sent} hint={`${active.summary.failed} failed`} />
              <KpiCard label="Bounces (24h)" value={active.summary.bounces} hint={`${active.summary.bounce_rate}%`} />
              <KpiCard label="Spam (24h)" value={active.summary.spam_reports} hint={`${active.summary.spam_rate}%`} />
            </div>
            <ul className="divide-y divide-slate-100 text-sm">
              {active.campaigns.map((c) => (
                <li key={c.campaign_id} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
                  <div className="min-w-0">
                    <p className="truncate font-medium text-slate-800">{c.name || c.campaign_id}</p>
                    <p className="text-xs text-slate-500">
                      {c.sent} sent · {c.failed} failed · last {formatDate(c.last_sent_at)}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <RatePill value={c.bounce_rate} tone={c.bounce_tone} title="Bounce rate" />
                    <RatePill value={c.spam_rate} tone={c.spam_tone} title="Spam rate" />
                    <StatusPill status={c.status} />
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
      </Card>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card
          title="Calendar archive"
          description={cal ? `${cal.summary.active_days} active days · ${cal.summary.sent} sent this month` : undefined}
        >
          {cal ? (
            <Calendar
              year={year}
              month={month}
              days={cal.days}
              selected={selected}
              onSelect={openDay}
              onMonthChange={(y, m) => {
                setYear(y);
                setMonth(m);
                setSelected(null);
                setDetail(null);
              }}
            />
          ) : (
            <div className="flex items-center gap-2 text-sm text-slate-500">
              <Spinner className="h-4 w-4" /> Loading…
            </div>
          )}
        </Card>

        <Card title="Day detail" description={selected ? formatDate(selected) : "Select a day on the calendar."}>
          {!selected ? (
            <p className="text-sm text-slate-500">Click any highlighted day to see its campaigns and send log.</p>
          ) : detailLoading ? (
            <div className="flex items-center gap-2 text-sm text-slate-500">
              <Spinner className="h-4 w-4" /> Loading…
            </div>
          ) : !detail ? (
            <p className="text-sm text-slate-500">No data for this day.</p>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                <MiniStat label="Sent" value={detail.totals.sent} />
                <MiniStat label="Failed" value={detail.totals.failed} />
                <MiniStat label="Dry runs" value={detail.totals.dry_run} />
                <MiniStat label="Bounces" value={detail.totals.bounces} hint={`${detail.totals.bounce_rate}%`} />
                <MiniStat label="Spam" value={detail.totals.spam_reports} hint={`${detail.totals.spam_rate}%`} />
                <MiniStat label="Unsubscribes" value={detail.totals.unsubscribes} />
              </div>

              <h4 className="mt-4 text-sm font-semibold text-brand-900">Campaigns</h4>
              {detail.campaigns.length === 0 ? (
                <p className="mt-1 text-sm text-slate-500">No campaigns sent on this day.</p>
              ) : (
                <ul className="mt-1 divide-y divide-slate-100 text-sm">
                  {detail.campaigns.map((c) => (
                    <li key={c.campaign_id} className="flex items-center justify-between gap-3 py-2">
                      <span className="truncate font-medium text-slate-800">{c.name || c.campaign_id}</span>
                      <span className="shrink-0 text-xs text-slate-500">
                        {c.sent} sent · {c.bounces} bounces
                      </span>
                    </li>
                  ))}
                </ul>
              )}

              <h4 className="mt-4 text-sm font-semibold text-brand-900">Send log</h4>
              {detail.log.length === 0 ? (
                <p className="mt-1 text-sm text-slate-500">No log entries.</p>
              ) : (
                <div className="mt-1 max-h-72 overflow-y-auto">
                  <table className="min-w-full text-xs">
                    <thead className="sticky top-0 bg-white">
                      <tr className="border-b border-slate-100 text-left uppercase tracking-wide text-slate-400">
                        <th className="py-1.5 pr-3 font-medium">Time</th>
                        <th className="py-1.5 pr-3 font-medium">Recipient</th>
                        <th className="py-1.5 pr-3 font-medium">Status</th>
                        <th className="py-1.5 font-medium">Detail</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-50">
                      {detail.log.map((row, i) => (
                        <tr key={i}>
                          <td className="whitespace-nowrap py-1.5 pr-3 text-slate-500">
                            {String(row.created_at || "").slice(11, 19)}
                          </td>
                          <td className="max-w-[12rem] truncate py-1.5 pr-3 text-slate-700">{row.email || "—"}</td>
                          <td className="py-1.5 pr-3">
                            <Badge value={row.status} />
                          </td>
                          <td className="max-w-[14rem] truncate py-1.5 text-slate-500">{row.error || row.subject || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </Card>
      </div>
    </>
  );
}
