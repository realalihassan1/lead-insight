"use client";

// Module 1 — Main Project Overview Dashboard.
// High-level project metrics: campaigns, leads, and the email
// deliverability KPIs (spam count / rate, bounce rate, deliverability).

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CampaignBarChart, CHART_COLORS, RateTrendChart, SentTrendChart, StatusDonut } from "@/components/charts";
import { DateRange, type DateRangeValue } from "@/components/DateRange";
import { KpiCard, MiniStat, RatePill, StatusPill, toneFor } from "@/components/crm";
import { Reveal } from "@/components/motion";
import { Alert, Badge, Button, Card, PageHeader, Tooltip } from "@/components/ui";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { CrmCampaign, CrmOverview, CrmTrend } from "@/lib/types";
import { formatDate } from "@/lib/format";

export default function CrmOverviewView() {
  const { dataVersion } = useAppState();
  const [range, setRange] = useState<DateRangeValue>({ from: "", to: "" });
  const [ov, setOv] = useState<CrmOverview | null>(null);
  const [trend, setTrend] = useState<CrmTrend | null>(null);
  const [campaigns, setCampaigns] = useState<CrmCampaign[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const opts = { from: range.from || undefined, to: range.to || undefined };
      const [o, t, c] = await Promise.all([
        api.crmOverview(opts),
        api.crmTrend({ ...opts, days: 30 }),
        api.crmCampaigns(opts),
      ]);
      setOv(o);
      setTrend(t);
      setCampaigns(c.campaigns);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [range]);

  useEffect(() => {
    load();
  }, [load, dataVersion]);

  const th = ov?.thresholds;
  const spamTone = th ? toneFor(ov!.rates.spam_rate, th.spam_rate_warning, th.spam_rate_critical) : "good";
  const bounceTone = th ? toneFor(ov!.rates.bounce_rate, th.bounce_rate_warning, th.bounce_rate_critical) : "good";
  const delivTone = ov ? (ov.rates.deliverability >= 98 ? "good" : ov.rates.deliverability >= 95 ? "warn" : "bad") : "good";

  const statusSlices = [
    { name: "Healthy", value: campaigns.filter((c) => c.status === "healthy").length, color: CHART_COLORS.green },
    { name: "Warning", value: campaigns.filter((c) => c.status === "warning").length, color: CHART_COLORS.yellow },
    { name: "Critical", value: campaigns.filter((c) => c.status === "critical").length, color: CHART_COLORS.red },
    { name: "No sends", value: campaigns.filter((c) => c.status === "inactive").length, color: CHART_COLORS.slate },
  ];

  return (
    <>
      <PageHeader
        title="Business Overview"
        description="Project-wide campaign, lead and email-health metrics. Spam complaints are only counted when they are recorded — SMTP servers do not report them."
        actions={
          <Button variant="secondary" onClick={load} loading={loading}>
            Refresh
          </Button>
        }
      />

      <Card className="mb-6" title="Reporting period" description="Filter every metric on this page by date.">
        <DateRange value={range} onChange={setRange} />
      </Card>

      {error && (
        <div className="mb-6">
          <Alert tone="error" title="Could not load CRM data">
            {error}
          </Alert>
        </div>
      )}

      {ov && (
        <>
          <div className="mb-2 flex items-center gap-1.5">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Key metrics</p>
            <Tooltip label="Spam complaints are only counted when they are recorded — SMTP servers do not report them.">
              <span className="cursor-help text-slate-400" aria-label="About these metrics">
                ⓘ
              </span>
            </Tooltip>
          </div>
          <Reveal className="grid grid-cols-1 min-[360px]:grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
            <KpiCard label="Total campaigns" value={ov.totals.campaigns_total} hint={`${ov.totals.campaigns_active} active in 24h`} />
            <KpiCard label="Total leads" value={ov.totals.leads_total} hint={`${ov.totals.leads_emailed} emailed`} />
            <KpiCard
              label="Emails sent"
              value={ov.period_metrics.sent}
              hint={`${ov.period_metrics.failed} failed · ${ov.period_metrics.dry_run} dry runs`}
              spark={trend?.days.map((d) => d.sent)}
              sparkColor={CHART_COLORS.brand}
            />
            <KpiCard
              label="Spam complaints"
              value={ov.period_metrics.spam_reports}
              hint={`${ov.rates.spam_rate}% spam rate`}
              tone={spamTone}
            />
            <KpiCard label="Bounce rate" value={`${ov.rates.bounce_rate}%`} hint={`${ov.period_metrics.bounces} hard bounces`} tone={bounceTone} />
            <KpiCard label="Deliverability" value={`${ov.rates.deliverability}%`} hint="accepted minus hard bounces" tone={delivTone} />
          </Reveal>

          <Reveal className="mt-6 grid gap-6 xl:grid-cols-3" delay={60}>
            <Card className="xl:col-span-2" title="Send volume" description="Emails accepted vs failed per day.">
              <SentTrendChart data={trend?.days || []} />
            </Card>
            <Card title="Campaign health" description="How each campaign is performing.">
              <StatusDonut data={statusSlices} />
            </Card>
          </Reveal>

          <Reveal className="mt-6 grid gap-6 xl:grid-cols-3" delay={90}>
            <Card className="xl:col-span-2" title="Email health trend" description="Bounce rate and spam rate over the period.">
              <RateTrendChart data={trend?.days || []} />
            </Card>

            <Card title="Today" description={formatDate(ov.today.date)}>
              <div className="grid grid-cols-2 gap-3">
                <MiniStat label="Sent" value={ov.today.sent} />
                <MiniStat label="Failed" value={ov.today.failed} />
                <MiniStat label="Bounces" value={ov.today.bounces} hint={`${ov.today.bounce_rate}%`} />
                <MiniStat label="Spam" value={ov.today.spam_reports} hint={`${ov.today.spam_rate}%`} />
                <MiniStat label="Campaigns" value={ov.today.campaigns} />
                <MiniStat label="Deliverability" value={`${ov.today.deliverability}%`} />
              </div>
              <p className="mt-3 text-xs text-slate-500">{ov.thresholds.note}</p>
            </Card>
          </Reveal>

          <Reveal className="mt-6 grid gap-6 xl:grid-cols-2" delay={120}>
            <Card title="Campaign comparison" description="Sent, bounces and spam per campaign.">
              <CampaignBarChart data={campaigns} />
            </Card>

            <Card
              title="Top campaigns"
              description="Newest activity first."
              actions={
                <Link href="/crm/campaigns" className="text-sm font-medium text-brand-700 hover:underline">
                  View all →
                </Link>
              }
            >
              {campaigns.length === 0 ? (
                <p className="text-sm text-slate-500">No campaigns in this period.</p>
              ) : (
                <ul className="divide-y divide-slate-100 text-sm">
                  {campaigns.slice(0, 6).map((c) => (
                    <li key={c.campaign_id} className="flex items-center justify-between gap-3 py-2">
                      <div className="min-w-0">
                        <p className="truncate font-medium text-slate-800">{c.name || c.campaign_id}</p>
                        <p className="text-xs text-slate-500">
                          {c.sent} sent · {formatDate(c.last_sent_at)}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <RatePill value={c.bounce_rate} tone={c.bounce_tone} title="Bounce rate" />
                        <StatusPill status={c.status} />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </Reveal>

          <p className="mt-4 text-xs text-slate-400">
            Generated {formatDate(ov.generated_at)} · period {ov.period.label}
            {ov.period.days ? ` (${ov.period.days} days)` : ""}
          </p>
        </>
      )}

      {!ov && loading && <p className="text-sm text-slate-500">Loading CRM metrics…</p>}
    </>
  );
}
