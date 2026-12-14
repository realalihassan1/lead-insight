"use client";

// Module 2 — Individual Email / Campaign Section.
// Per-campaign metrics: sent, deliverability, spam score/rate and bounce
// rate, with a detail drawer to inspect and record spam complaints.

import { useCallback, useEffect, useMemo, useState } from "react";
import { CampaignBarChart } from "@/components/charts";
import { DateRange, type DateRangeValue } from "@/components/DateRange";
import { KpiCard, MiniStat, RatePill, StatusPill, toneFor } from "@/components/crm";
import { Alert, Badge, Button, Card, Drawer, Field, inputCls, PageHeader, Spinner } from "@/components/ui";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { CrmCampaign, CrmOverview, SpamReport } from "@/lib/types";
import { formatDate } from "@/lib/format";

type SortKey = "sent" | "bounce_rate" | "spam_rate" | "deliverability" | "last_sent_at";

export default function CrmCampaignsView() {
  const { dataVersion } = useAppState();
  const [range, setRange] = useState<DateRangeValue>({ from: "", to: "" });
  const [campaigns, setCampaigns] = useState<CrmCampaign[]>([]);
  const [ov, setOv] = useState<CrmOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sort, setSort] = useState<SortKey>("last_sent_at");
  const [selected, setSelected] = useState<CrmCampaign | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const opts = { from: range.from || undefined, to: range.to || undefined };
      const [c, o] = await Promise.all([api.crmCampaigns(opts), api.crmOverview(opts)]);
      setCampaigns(c.campaigns);
      setOv(o);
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

  const sorted = useMemo(() => {
    const rows = [...campaigns];
    rows.sort((a, b) => {
      if (sort === "last_sent_at") return String(b.last_sent_at || "").localeCompare(String(a.last_sent_at || ""));
      return (b[sort] as number) - (a[sort] as number);
    });
    return rows;
  }, [campaigns, sort]);

  const th = ov?.thresholds;

  return (
    <>
      <PageHeader
        title="Campaigns"
        description="Per-campaign performance. Spam rate is only meaningful when complaints have been recorded for that campaign."
        actions={
          <Button variant="secondary" onClick={load} loading={loading}>
            Refresh
          </Button>
        }
      />

      <Card className="mb-6" title="Reporting period">
        <DateRange value={range} onChange={setRange} />
      </Card>

      {error && (
        <div className="mb-6">
          <Alert tone="error" title="Could not load campaigns">
            {error}
          </Alert>
        </div>
      )}

      {ov && (
        <div className="mb-6 grid grid-cols-1 min-[360px]:grid-cols-2 gap-3 lg:grid-cols-4">
          <KpiCard label="Campaigns" value={campaigns.length} hint={`${ov.totals.campaigns_active} active in 24h`} />
          <KpiCard label="Emails sent" value={ov.period_metrics.sent} hint={`${ov.period_metrics.failed} failed`} />
          <KpiCard
            label="Avg bounce rate"
            value={`${ov.rates.bounce_rate}%`}
            tone={th ? toneFor(ov.rates.bounce_rate, th.bounce_rate_warning, th.bounce_rate_critical) : "good"}
          />
          <KpiCard
            label="Avg spam rate"
            value={`${ov.rates.spam_rate}%`}
            tone={th ? toneFor(ov.rates.spam_rate, th.spam_rate_warning, th.spam_rate_critical) : "good"}
          />
        </div>
      )}

      <Card className="mb-6" title="Volume by campaign" description="Sent, bounces and spam per campaign.">
        <CampaignBarChart data={campaigns} />
      </Card>

      <Card
        title="Campaign metrics"
        description="Click a row for the full breakdown."
        actions={
          <label className="flex items-center gap-2 text-xs text-slate-500">
            Sort
            <select value={sort} onChange={(e) => setSort(e.target.value as SortKey)} className={`${inputCls} w-44 py-1.5`}>
              <option value="last_sent_at">Most recent</option>
              <option value="sent">Most sent</option>
              <option value="bounce_rate">Highest bounce rate</option>
              <option value="spam_rate">Highest spam rate</option>
              <option value="deliverability">Best deliverability</option>
            </select>
          </label>
        }
      >
        {loading && campaigns.length === 0 ? (
          <div className="flex items-center gap-2 py-6 text-sm text-slate-500">
            <Spinner className="h-4 w-4" /> Loading campaigns…
          </div>
        ) : sorted.length === 0 ? (
          <p className="py-4 text-sm text-slate-500">No campaigns in this period.</p>
        ) : (
          <div className="-mx-5 overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead>
                <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
                  <th className="px-5 py-2 font-medium">Campaign</th>
                  <th className="px-3 py-2 text-right font-medium">Sent</th>
                  <th className="px-3 py-2 text-right font-medium">Failed</th>
                  <th className="px-3 py-2 text-right font-medium">Deliverability</th>
                  <th className="px-3 py-2 text-right font-medium">Bounce rate</th>
                  <th className="px-3 py-2 text-right font-medium">Spam rate</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-5 py-2 font-medium">Last sent</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {sorted.map((c) => (
                  <tr
                    key={c.campaign_id}
                    onClick={() => setSelected(c)}
                    className="cursor-pointer transition hover:bg-brand-50/60"
                  >
                    <td className="max-w-[18rem] px-5 py-2.5">
                      <p className="truncate font-medium text-slate-800">{c.name || c.campaign_id}</p>
                      <p className="truncate text-xs text-slate-400">
                        {c.kind}
                        {c.proposal_category ? ` · ${c.proposal_category}` : ""}
                      </p>
                    </td>
                    <td className="px-3 py-2.5 text-right tabular-nums text-slate-700">{c.sent}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums text-slate-500">{c.failed}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums text-slate-700">{c.deliverability}%</td>
                    <td className="px-3 py-2.5 text-right">
                      <RatePill value={c.bounce_rate} tone={c.bounce_tone} title={`${c.bounces} bounces`} />
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <RatePill value={c.spam_rate} tone={c.spam_tone} title={`${c.spam_reports} spam complaints`} />
                    </td>
                    <td className="px-3 py-2.5">
                      <StatusPill status={c.status} />
                    </td>
                    <td className="whitespace-nowrap px-5 py-2.5 text-xs text-slate-500">{formatDate(c.last_sent_at) || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {selected && (
        <CampaignDetail
          campaign={selected}
          thresholds={th}
          onClose={() => setSelected(null)}
          onChanged={() => {
            load();
          }}
        />
      )}
    </>
  );
}

function CampaignDetail({
  campaign,
  thresholds,
  onClose,
  onChanged,
}: {
  campaign: CrmCampaign;
  thresholds?: CrmOverview["thresholds"];
  onClose: () => void;
  onChanged: () => void;
}) {
  const [spam, setSpam] = useState<SpamReport[]>([]);
  const [loading, setLoading] = useState(true);
  const [email, setEmail] = useState("");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadSpam = useCallback(async () => {
    setLoading(true);
    try {
      const { items } = await api.crmSpam();
      setSpam(items.filter((s) => s.campaign_id === campaign.campaign_id));
    } catch {
      setSpam([]);
    } finally {
      setLoading(false);
    }
  }, [campaign.campaign_id]);

  useEffect(() => {
    loadSpam();
  }, [loadSpam]);

  const add = async () => {
    if (!email.trim()) return;
    setSaving(true);
    setError(null);
    try {
      await api.crmAddSpam({ email: email.trim(), campaign_id: campaign.campaign_id, source: "manual" });
      setEmail("");
      setNote("");
      await loadSpam();
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (id: number) => {
    try {
      await api.crmDeleteSpam(id);
      await loadSpam();
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  };

  return (
    <Drawer open title={campaign.name || campaign.campaign_id} onClose={onClose} width="xl">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <MiniStat label="Sent" value={campaign.sent} />
        <MiniStat label="Failed" value={campaign.failed} />
        <MiniStat label="Dry runs" value={campaign.dry_run} />
        <MiniStat label="Unsubscribes" value={campaign.unsubscribes} />
        <MiniStat label="Deliverability" value={`${campaign.deliverability}%`} />
        <MiniStat label="Bounce rate" value={`${campaign.bounce_rate}%`} hint={`${campaign.bounces} bounces`} />
        <MiniStat label="Spam rate" value={`${campaign.spam_rate}%`} hint={`${campaign.spam_reports} complaints`} />
        <MiniStat label="Failure rate" value={`${campaign.failure_rate}%`} />
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2 text-sm text-slate-600">
        <StatusPill status={campaign.status} />
        <Badge value={campaign.kind} />
        {campaign.paused && <Badge value="PAUSED" title={campaign.pause_reason} />}
        <span className="text-xs text-slate-400">
          First sent {formatDate(campaign.first_sent_at) || "—"} · last sent {formatDate(campaign.last_sent_at) || "—"}
        </span>
      </div>

      {thresholds && (
        <p className="mt-3 text-xs text-slate-500">
          Thresholds — spam: warn {thresholds.spam_rate_warning}% / critical {thresholds.spam_rate_critical}%; bounce: warn{" "}
          {thresholds.bounce_rate_warning}% / critical {thresholds.bounce_rate_critical}%.
        </p>
      )}

      <div className="mt-5 border-t border-slate-100 pt-4">
        <h4 className="text-sm font-semibold text-brand-900">Spam complaints</h4>
        <p className="mt-0.5 text-xs text-slate-500">
          SMTP does not report spam complaints. Record them here (or import from your mailbox provider) so the spam rate is accurate.
        </p>

        {error && (
          <div className="mt-3">
            <Alert tone="error">{error}</Alert>
          </div>
        )}

        <div className="mt-3 flex flex-wrap items-end gap-2">
          <Field label="Email address" htmlFor="spam-email">
            <input
              id="spam-email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="complained@example.com"
              className={`${inputCls} w-64`}
            />
          </Field>
          <Field label="Note (optional)" htmlFor="spam-note">
            <input id="spam-note" value={note} onChange={(e) => setNote(e.target.value)} className={`${inputCls} w-56`} />
          </Field>
          <Button onClick={add} loading={saving} disabled={!email.trim()}>
            Record complaint
          </Button>
        </div>

        <div className="mt-3">
          {loading ? (
            <p className="text-sm text-slate-500">Loading…</p>
          ) : spam.length === 0 ? (
            <p className="text-sm text-slate-500">No complaints recorded for this campaign.</p>
          ) : (
            <ul className="divide-y divide-slate-100 text-sm">
              {spam.map((s) => (
                <li key={s.id} className="flex items-center justify-between gap-3 py-2">
                  <div className="min-w-0">
                    <p className="truncate font-medium text-slate-800">{s.email}</p>
                    <p className="text-xs text-slate-500">
                      {formatDate(s.created_at)} · {s.source}
                      {s.note ? ` · ${s.note}` : ""}
                    </p>
                  </div>
                  <Button variant="ghost" onClick={() => remove(s.id)}>
                    Remove
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Drawer>
  );
}
