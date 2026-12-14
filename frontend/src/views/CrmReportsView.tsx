"use client";

// Module 4 — Reporting & Date Filtering.
// Save a snapshot report for any date range (or "today"), review saved
// reports, and export the underlying data as CSV.

import { useCallback, useEffect, useState } from "react";
import { DateRange, presetRange, type DateRangeValue } from "@/components/DateRange";
import { KpiCard, MiniStat, RatePill, StatusPill } from "@/components/crm";
import { Alert, Button, Card, Field, inputCls, Modal, PageHeader, Spinner } from "@/components/ui";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { CrmReport } from "@/lib/types";
import { formatDate } from "@/lib/format";

export default function CrmReportsView() {
  const { dataVersion } = useAppState();
  const [range, setRange] = useState<DateRangeValue>(presetRange("today"));
  const [name, setName] = useState("");
  const [reports, setReports] = useState<CrmReport[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [open, setOpen] = useState<CrmReport | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { reports: rows } = await api.crmReports();
      setReports(rows);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, dataVersion]);

  const save = async (opts?: { today?: boolean }) => {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const r = opts?.today ? presetRange("today") : range;
      const saved = await api.crmSaveReport({
        name: name.trim() || undefined,
        from: r.from || undefined,
        to: r.to || undefined,
      });
      setNotice(`Saved “${saved.name}”.`);
      setName("");
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (id: number) => {
    try {
      await api.crmDeleteReport(id);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  };

  const exportHref = api.crmExportUrl({ from: range.from || undefined, to: range.to || undefined, kind: "campaigns" });

  return (
    <>
      <PageHeader
        title="Reports"
        description="Save point-in-time snapshots of your campaign metrics and export the raw data for any date range."
      />

      {error && (
        <div className="mb-6">
          <Alert tone="error" title="Something went wrong">
            {error}
          </Alert>
        </div>
      )}
      {notice && (
        <div className="mb-6">
          <Alert tone="success" onClose={() => setNotice(null)}>
            {notice}
          </Alert>
        </div>
      )}

      <Card className="mb-6" title="Generate a report" description="Pick a range, name it, and save a snapshot.">
        <DateRange value={range} onChange={setRange} />
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <Field label="Report name (optional)" htmlFor="report-name">
            <input
              id="report-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Weekly deliverability"
              className={`${inputCls} w-72`}
            />
          </Field>
          <Button onClick={() => save()} loading={saving}>
            Save report
          </Button>
          <Button variant="secondary" onClick={() => save({ today: true })} loading={saving}>
            Save today&apos;s report
          </Button>
          <a
            href={exportHref}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-white px-4 py-2 text-sm font-semibold text-brand-800 shadow-sm ring-1 ring-inset ring-slate-300 transition hover:bg-brand-50 hover:ring-brand-300"
          >
            Export CSV
          </a>
        </div>
        <p className="mt-2 text-xs text-slate-500">
          The CSV contains one row per campaign for the selected range. Leave the dates empty to export all time.
        </p>
      </Card>

      <Card title="Saved reports" description={`${reports.length} saved`}>
        {loading && reports.length === 0 ? (
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <Spinner className="h-4 w-4" /> Loading…
          </div>
        ) : reports.length === 0 ? (
          <p className="text-sm text-slate-500">No reports saved yet.</p>
        ) : (
          <ul className="divide-y divide-slate-100 text-sm">
            {reports.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <p className="truncate font-medium text-slate-800">{r.name}</p>
                  <p className="text-xs text-slate-500">
                    {r.period_from || "start"} → {r.period_to || "today"} · saved {formatDate(r.created_at)}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <Button variant="secondary" onClick={() => setOpen(r)}>
                    View
                  </Button>
                  <Button variant="ghost" onClick={() => remove(r.id)}>
                    Delete
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {open && <ReportDetail report={open} onClose={() => setOpen(null)} />}
    </>
  );
}

function ReportDetail({ report, onClose }: { report: CrmReport; onClose: () => void }) {
  const ov = report.snapshot?.overview;
  const campaigns = report.snapshot?.campaigns || [];
  return (
    <Modal open title={report.name} onClose={onClose} size="xl">
      <p className="text-xs text-slate-500">
        Period {report.period_from || "start"} → {report.period_to || "today"} · saved {formatDate(report.created_at)}
      </p>

      {ov && (
        <>
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <KpiCard label="Campaigns" value={ov.totals.campaigns_total} />
            <KpiCard label="Leads" value={ov.totals.leads_total} />
            <KpiCard label="Sent" value={ov.period_metrics.sent} hint={`${ov.period_metrics.failed} failed`} />
            <KpiCard label="Deliverability" value={`${ov.rates.deliverability}%`} />
            <KpiCard label="Bounce rate" value={`${ov.rates.bounce_rate}%`} hint={`${ov.period_metrics.bounces} bounces`} />
            <KpiCard label="Spam rate" value={`${ov.rates.spam_rate}%`} hint={`${ov.period_metrics.spam_reports} complaints`} />
            <MiniStat label="Unsubscribes" value={ov.totals.unsubscribes} />
            <MiniStat label="Active (24h)" value={ov.totals.campaigns_active} />
          </div>

          <h4 className="mt-5 text-sm font-semibold text-brand-900">Campaigns</h4>
          {campaigns.length === 0 ? (
            <p className="mt-1 text-sm text-slate-500">No campaigns in this snapshot.</p>
          ) : (
            <div className="mt-1 overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500">
                    <th className="py-2 pr-3 font-medium">Campaign</th>
                    <th className="py-2 pr-3 text-right font-medium">Sent</th>
                    <th className="py-2 pr-3 text-right font-medium">Bounce</th>
                    <th className="py-2 pr-3 text-right font-medium">Spam</th>
                    <th className="py-2 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {campaigns.map((c) => (
                    <tr key={c.campaign_id}>
                      <td className="max-w-[16rem] truncate py-2 pr-3 font-medium text-slate-800">{c.name || c.campaign_id}</td>
                      <td className="py-2 pr-3 text-right tabular-nums text-slate-700">{c.sent}</td>
                      <td className="py-2 pr-3 text-right">
                        <RatePill value={c.bounce_rate} tone={c.bounce_tone} />
                      </td>
                      <td className="py-2 pr-3 text-right">
                        <RatePill value={c.spam_rate} tone={c.spam_tone} />
                      </td>
                      <td className="py-2">
                        <StatusPill status={c.status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </Modal>
  );
}
