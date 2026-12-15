"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Alert, Badge, Button, Card, Metric, PageHeader, ProgressBar, Spinner } from "@/components/ui";
import { DraftEditor, SendConfirmModal, SendResultCard, useDraftSender } from "@/components/drafts";
import { api, ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { CampaignQueueItem, CampaignQueueResponse, Draft, Proposal, RecipientType, SenderAccount } from "@/lib/types";

const message = (e: unknown) => e instanceof ApiError ? e.message : String(e);
const active = (s: string) => ["QUEUED", "PREPARING", "READY_TO_SEND", "AWAITING_REVIEW", "RUNNING", "PAUSED"].includes(s);

export default function CampaignQueueView() {
  const router = useRouter();
  const [data, setData] = useState<CampaignQueueResponse | null>(null);
  const [selected, setSelected] = useState<CampaignQueueItem | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [loading, setLoading] = useState(true);
  const [campaignDrafts, setCampaignDrafts] = useState<Draft[]>([]);
  const [editorId, setEditorId] = useState<number | null>(null);
  const [confirmDrafts, setConfirmDrafts] = useState<Draft[] | null>(null);
  const [detailsLoading, setDetailsLoading] = useState(false);
  const [draftBusy, setDraftBusy] = useState<number | null>(null);
  const [notice, setNotice] = useState("");
  const [period, setPeriod] = useState<"hour" | "24h" | "month" | "all">("24h");
  const [accounts, setAccounts] = useState<SenderAccount[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [recipientTypes, setRecipientTypes] = useState<RecipientType[]>([]);
  const detailsRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    Promise.all([api.accounts(), api.proposals(), api.recipientTypes()])
      .then(([a, p, t]) => {
        setAccounts(a.accounts);
        setProposals(p.proposals);
        setRecipientTypes(t.types);
      })
      .catch((e) => setError(message(e)));
  }, []);

  const load = useCallback(async () => {
    try {
      const result = await api.campaignQueue(period);
      setData(result);
      if (selected && result.campaigns.some((campaign) => campaign.id === selected.id)) {
        const [detail, draftResult] = await Promise.all([
          api.campaignQueueDetail(selected.id),
          api.drafts(undefined, selected.id),
        ]);
        setSelected(detail);
        setCampaignDrafts(draftResult.drafts);
      } else if (selected) {
        const detail = await api.campaignQueueDetail(selected.id);
        setSelected(detail);
      }
      setError("");
    } catch (e) {
      setError(message(e));
    } finally {
      setLoading(false);
    }
  }, [selected?.id, period]);

  const sender = useDraftSender(() => { void load(); });

  const selectCampaign = async (campaign: CampaignQueueItem) => {
    setSelected(campaign);
    setCampaignDrafts([]);
    setDetailsLoading(true);
    try {
      const [detail, draftResult] = await Promise.all([
        api.campaignQueueDetail(campaign.id),
        api.drafts(undefined, campaign.id),
      ]);
      setSelected(detail);
      setCampaignDrafts(draftResult.drafts);
      window.requestAnimationFrame(() => detailsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
    } catch (e) {
      setError(message(e));
    } finally {
      setDetailsLoading(false);
    }
  };

  const approveCampaignDrafts = async () => {
    if (!selected) return;
    const ids = campaignDrafts.filter((d) => d.status === "AWAITING_REVIEW" || d.status === "DRAFT").map((d) => d.id);
    if (!ids.length) return;
    setBusy(selected.id);
    try {
      const result = await api.approveMany(ids);
      setNotice(result.failed.length
        ? `${result.approved.length} marked ready. ${result.failed.length} need attention: ${result.failed.map((f) => f.reason).join(" · ")}`
        : `${result.approved.length} email${result.approved.length === 1 ? "" : "s"} marked ready to send.`);
      await load();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy("");
    }
  };

  const discardDraft = async (draft: Draft) => {
    if (!window.confirm(`Discard the email to ${draft.recipient_email}? It will not be sent. You can reopen it later.`)) return;
    setDraftBusy(draft.id);
    setError("");
    try {
      await api.cancelDraft(draft.id);
      setNotice(`Email to ${draft.recipient_email} was discarded and removed from the pending queue.`);
      await load();
    } catch (e) {
      setError(message(e));
    } finally {
      setDraftBusy(null);
    }
  };

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [load]);

  const action = async (cid: string, kind: "start-dry" | "start-live" | "pause" | "resume" | "cancel") => {
    if (kind === "start-live" && !window.confirm("Start live sending for this campaign? Emails will be sent to its approved recipients.")) return;
    if (kind === "cancel" && !window.confirm("Cancel this campaign and its queued emails? An email already being sent may finish.")) return;
    setBusy(cid);
    try {
      if (kind === "start-dry") await api.startCampaign(cid, true, false);
      if (kind === "start-live") await api.startCampaign(cid, false, true);
      if (kind === "pause") await api.pauseCampaign(cid, "Paused by user.");
      if (kind === "resume") await api.resumeCampaign(cid);
      if (kind === "cancel") await api.cancelCampaign(cid);
      await load();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy("");
    }
  };

  const totals = data?.totals;
  return (
    <>
      <PageHeader
        title="Campaign Queue"
        description="Run approved campaigns independently and track each recipient as it moves through the shared sending queue."
        actions={
          <>
            <label className="flex items-center gap-2 text-sm text-slate-600">
              <span className="sr-only">Campaign queue time range</span>
              <select className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm" value={period} onChange={(e) => setPeriod(e.target.value as typeof period)}>
                <option value="hour">Last Hour</option>
                <option value="24h">Last 24 Hours</option>
                <option value="month">Last Month</option>
                <option value="all">All Time</option>
              </select>
            </label>
            <Button variant="secondary" onClick={() => void load()} loading={loading} disabled={loading}>Refresh</Button>
            <Button onClick={() => router.push("/leads")}>Write a campaign</Button>
          </>
        }
      />

      {error && <div className="mb-5"><Alert tone="error" title="Could not update campaign queue">{error}</Alert></div>}
      {notice && <div className="mb-5"><Alert tone="success" onClose={() => setNotice("")}>{notice}</Alert></div>}
      {sender.error && <div className="mb-5"><Alert tone="error" title="Could not queue this email">{sender.error}</Alert></div>}
      <div className="mb-6 grid grid-cols-1 min-[360px]:grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-9">
        <Metric label="Campaigns" value={totals?.campaigns ?? "—"} hint={`${totals?.active ?? 0} active or paused`} />
        <Metric label="Queued" value={totals?.queued ?? "—"} />
        <Metric label="Retrying" value={totals?.retrying ?? "—"} />
        <Metric label="Processing" value={totals?.processing ?? "—"} />
        <Metric label="Processed" value={totals?.processed ?? "—"} />
        <Metric label="Sent" value={totals?.accepted ?? "—"} hint="Accepted by SMTP; delivery is not confirmed" />
        <Metric label="Delivered" value={totals?.delivered ?? "—"} hint="Provider-confirmed" />
        <Metric label="Bounced" value={totals?.bounced ?? "—"} />
        <Metric label="Failed" value={totals?.failed ?? "—"} />
      </div>
      {data?.delivery_note && <p className="mb-5 text-xs text-slate-500">{data.delivery_note}</p>}

      <Card title="Campaigns" description={`Active campaigns plus campaigns created in ${period === "hour" ? "the last hour" : period === "24h" ? "the last 24 hours" : period === "month" ? "the last month" : "all time"}. Active campaigns are always included.`}>
        {loading && !data ? <div className="flex items-center gap-2 py-5 text-sm text-slate-500"><Spinner className="h-4 w-4" /> Loading queue…</div>
          : !data?.campaigns.length ? <div className="py-5 text-sm text-slate-500">No campaigns yet. Write a campaign from your qualified leads to get started.</div>
          : <div className="space-y-3">{data.campaigns.map((c) => {
            const generating = ["PENDING", "PROCESSING"].includes(c.execution_status || "");
            const total = generating ? c.generation_total ?? c.jobs_total : c.jobs_total;
            return <article key={c.id} className="rounded-xl border border-slate-200 p-4 transition hover:border-brand-200 hover:shadow-card sm:p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0"><button className="break-words text-left font-semibold text-brand-900 hover:text-brand-700" onClick={() => void selectCampaign(c)}>{c.name || c.id}</button>
                  <p className="mt-1 text-sm font-medium text-slate-700"><span className="text-xs font-semibold uppercase tracking-wide text-slate-500">Created</span> · {formatDate(c.created_at)}</p>
                  {c.started_at && <p className="mt-0.5 text-xs text-slate-500">Started · {formatDate(c.started_at)}</p>}
                </div>
                <Badge value={c.status} />
              </div>
              <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_repeat(5,auto)] xl:items-end">
                <div className="min-w-0"><div className="mb-1 flex justify-between gap-3 text-xs text-slate-600"><span>Progress · {c.processed}/{total}</span><span className="font-semibold tabular-nums">{c.progress}%</span></div><ProgressBar current={c.processed} total={total} />{c.generation_message && generating && <p className="mt-1 truncate text-xs text-slate-500">{c.generation_message}</p>}</div>
                <p className="text-sm text-slate-600">Sent <strong className="text-brand-900">{c.accepted}</strong><span className="ml-1 text-xs text-slate-500">· SMTP accepted</span></p>
                <p className="text-sm text-slate-600">Failed <strong className="text-brand-900">{c.failed}</strong></p>
                <p className="text-sm text-slate-600">Queued <strong className="text-brand-900">{Math.max(0, c.jobs_pending - c.jobs_retrying)}</strong></p>
                <p className="text-sm text-slate-600">Retrying <strong className="text-brand-900">{c.jobs_retrying}</strong>{c.next_retry_at && <span className="mt-1 block text-xs text-amber-700">Waiting · next attempt {formatDate(c.next_retry_at)}</span>}{c.next_retry_reason && <span className="mt-1 block max-w-xs text-xs text-amber-700">{c.next_retry_reason}</span>}</p>
                <p className="text-sm text-slate-600">Processing <strong className="text-brand-900">{c.jobs_processing}</strong></p>
              </div>
              <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
                {(c.drafts_ready ?? 0) > 0 && !generating && (c.jobs_total === 0 || (c.dry_run > 0 && c.accepted === 0 && !c.cancelled)) && <><Button className="px-2.5 py-1.5 text-xs" variant="secondary" disabled={busy === c.id} onClick={() => void action(c.id, "start-dry")}>Dry run</Button><Button className="px-2.5 py-1.5 text-xs" disabled={busy === c.id} onClick={() => void action(c.id, "start-live")}>Start live</Button></>}
                {(c.drafts_total ?? 0) > 0 && <Button className="px-2.5 py-1.5 text-xs" variant={(c.drafts_review ?? 0) > 0 ? "success" : "secondary"} onClick={() => void selectCampaign(c)}>Review Emails{c.drafts_review != null ? ` (${c.drafts_review})` : ""}</Button>}
                {c.status === "PAUSED" && <Button className="px-2.5 py-1.5 text-xs" disabled={busy === c.id} onClick={() => void action(c.id, "resume")}>Resume</Button>}
                {["QUEUED", "RUNNING"].includes(c.status) && <Button className="px-2.5 py-1.5 text-xs" variant="secondary" disabled={busy === c.id} onClick={() => void action(c.id, "pause")}>Pause</Button>}
                {active(c.status) && <Button className="px-2.5 py-1.5 text-xs" variant="danger" disabled={busy === c.id} onClick={() => void action(c.id, "cancel")}>Cancel</Button>}
                <Button className="px-2.5 py-1.5 text-xs" variant="ghost" onClick={() => void selectCampaign(c)}>View details</Button>
              </div>
            </article>;
          })}</div>}
      </Card>

      {selected && <div ref={detailsRef} id="campaign-queue-details" className="scroll-mt-6"><Card className="mt-6" title={selected.name || selected.id} description={`Created ${formatDate(selected.created_at)} · Started ${formatDate(selected.started_at)} · Completed ${formatDate(selected.completed_at)}`} actions={<div className="flex gap-2">{campaignDrafts.some((d) => d.status === "AWAITING_REVIEW" || d.status === "DRAFT") && <Button variant="success" disabled={busy === selected.id} loading={busy === selected.id} onClick={() => void approveCampaignDrafts()}>Mark all safe emails ready</Button>}<Button variant="ghost" onClick={() => { setSelected(null); setCampaignDrafts([]); }}>Close</Button></div>}>
        <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4">
          <Metric label="Recipients" value={selected.jobs_total} /><Metric label="Sent" value={selected.accepted} hint="Accepted by SMTP" /><Metric label="Failed" value={selected.failed} /><Metric label="Queued" value={Math.max(0, selected.jobs_pending - selected.jobs_retrying)} /><Metric label="Retrying" value={selected.jobs_retrying} hint={selected.next_retry_at ? `Next attempt ${formatDate(selected.next_retry_at)}` : undefined} /><Metric label="Processing" value={selected.jobs_processing} /><Metric label="Delivered confirmed" value={selected.delivered} /><Metric label="Bounced" value={selected.bounced} />
        </div>
        {detailsLoading ? <div className="mt-5 flex items-center gap-2 text-sm text-slate-500"><Spinner className="h-4 w-4" /> Loading campaign emails…</div> : campaignDrafts.length > 0 && <div className="mt-6"><h3 className="mb-2 font-semibold">Campaign emails ({campaignDrafts.length})</h3><div className="-mx-5 overflow-x-auto"><table className="min-w-[760px] w-full text-sm"><thead><tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500"><th className="px-5 py-2">Recipient</th><th className="px-3 py-2">Subject</th><th className="px-3 py-2">Status</th><th className="px-5 py-2">Actions</th></tr></thead><tbody className="divide-y divide-slate-100">{campaignDrafts.map((d) => <tr key={d.id}><td className="px-5 py-2.5"><p>{d.business_name || d.recipient_name}</p><p className="text-xs text-slate-500">{d.recipient_email}</p></td><td className="max-w-xs truncate px-3 py-2.5">{d.subject}</td><td className="px-3 py-2.5"><Badge value={d.status} /></td><td className="px-5 py-2.5"><div className="flex flex-wrap gap-2"><Button className="px-2.5 py-1 text-xs" variant="secondary" onClick={() => setEditorId(d.id)}>Review / edit</Button>{["DRAFT", "AWAITING_REVIEW", "APPROVED"].includes(d.status) && <Button className="px-2.5 py-1 text-xs" variant="danger" loading={draftBusy === d.id} disabled={draftBusy != null || busy === selected.id} onClick={() => void discardDraft(d)}>Discard email</Button>}</div></td></tr>)}</tbody></table></div></div>}
      {selected.jobs?.length ? <div className="mt-6 -mx-5 overflow-x-auto"><h3 className="mb-2 px-5 font-semibold">Queue history</h3><table className="min-w-[720px] w-full text-sm"><thead><tr className="border-b border-slate-100 text-left text-xs uppercase tracking-wide text-slate-500"><th className="px-5 py-2">Recipient</th><th className="px-3 py-2">Status</th><th className="px-3 py-2">Attempts</th><th className="px-3 py-2">Updated</th><th className="px-5 py-2">Details</th></tr></thead><tbody className="divide-y divide-slate-100">{selected.jobs.map((j) => <tr key={j.id}><td className="px-5 py-2.5"><p className="break-all font-medium">{j.recipient_name || j.business_name || j.recipient_email}</p><p className="break-all text-xs text-slate-500">{j.recipient_email}</p></td><td className="px-3 py-2.5"><Badge value={j.status} /></td><td className="px-3 py-2.5">{j.attempts}</td><td className="px-3 py-2.5">{formatDate(j.updated_at)}</td><td className="max-w-sm break-words px-5 py-2.5 text-xs text-rose-700">{j.status === "RETRYING" && <p className="mb-1 font-medium text-amber-700">Next attempt · {formatDate(j.available_at)}</p>}{j.error || (j.accepted_at ? `Accepted ${formatDate(j.accepted_at)}` : "—")}</td></tr>)}</tbody></table></div> : !detailsLoading && campaignDrafts.length === 0 && <p className="mt-5 text-sm text-slate-500">{selected.generation_error || selected.generation_message || "No emails are available for this campaign yet."}</p>}
      </Card></div>}
      <DraftEditor draftId={editorId} onClose={() => setEditorId(null)} onChanged={() => void load()} onSendNow={(draft) => { setEditorId(null); setConfirmDrafts([draft]); }} accounts={accounts} proposals={proposals} recipientTypes={recipientTypes} />
      <SendConfirmModal drafts={confirmDrafts} accounts={accounts} dryRun={sender.dryRun} onCancel={() => setConfirmDrafts(null)} onRemove={(id) => setConfirmDrafts((items) => (items || []).filter((item) => item.id !== id))} onConfirm={(ids) => { setConfirmDrafts(null); sender.start(ids); }} />
      {sender.job.job && <div className="mt-6"><Card title="Email queue request" description={sender.job.job.status === "running" || sender.job.job.status === "queued" ? "Adding the selected email to the campaign queue…" : `Queue request ${sender.job.job.status}.`}><div className="flex items-center gap-3"><Badge value={sender.job.job.status} />{(sender.job.job.status === "running" || sender.job.job.status === "queued") && <Spinner className="h-4 w-4" />}</div></Card></div>}
      {sender.result && <div className="mt-6"><SendResultCard result={sender.result} /></div>}
    </>
  );
}
