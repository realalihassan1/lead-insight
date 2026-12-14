"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DataTable } from "@/components/DataTable";
import { accountLabel, DecisionBadge, DraftEditor, SendConfirmModal, SendResultCard, StatusBadge, TONES, useDraftSender } from "@/components/drafts";
import { Alert, Badge, Button, Card, Field, inputCls, Modal, PageHeader } from "@/components/ui";
import { JobPanel } from "@/components/shell";
import { useEmailRefs } from "@/components/workspace";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import { formatDate, websiteHref } from "@/lib/format";
import { useJob } from "@/lib/app-state";
import type { WebsiteBatchRow, WebsiteRecent, WebsiteResult, Job, WebsiteBatchResult, WebsiteDraftBatchResult, Draft } from "@/lib/types";

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

const DECISION_TEXT: Record<string, { tone: "success" | "error" | "warning"; title: string }> = {
  suitable: { tone: "success", title: "Suitable prospect" },
  not_suitable: { tone: "error", title: "Not suitable" },
  needs_review: { tone: "warning", title: "Needs human review" },
};

export default function WebsiteOutreachView() {
  const { dataVersion } = useAppState();
  const refs = useEmailRefs();
  const directoryImport = useRef(false);

  const [url, setUrl] = useState("");
  const [notes, setNotes] = useState("");
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<WebsiteResult | null>(null);
  const [bulkUrls, setBulkUrls] = useState("");
  const [bulkRows, setBulkRows] = useState<WebsiteBatchRow[]>([]);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [batchId, setBatchId] = useState<string | undefined>(() => {
    try {
      const saved = window.localStorage.getItem("onexa.websiteOutreachBatch");
      if (saved) window.localStorage.setItem("onexa.websiteOutreachBatch", saved);
      return saved || undefined;
    } catch { return undefined; }
  });
  const [batchJobId, setBatchJobId] = useState<string>();
  const [batchProgress, setBatchProgress] = useState({ current: 0, total: 0, message: "" });
  const [batchJobProgress, setBatchJobProgress] = useState<{ current: number; total: number; message: string }>({ current: 0, total: 0, message: "" });
  const [batches, setBatches] = useState<Array<{ id: string; source: string; created_at: string; status: string; total: number; processed: number; emails_found: number; no_email: number; failed: number }>>([]);
  const [batchFilter, setBatchFilter] = useState("qualified");
  const [reviewOpen, setReviewOpen] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [bulkWriteMessage, setBulkWriteMessage] = useState("");
  const [bulkDrafts, setBulkDrafts] = useState<Draft[]>([]);
  const [draftResults, setDraftResults] = useState<WebsiteDraftBatchResult["results"]>([]);
  const [bulkCreateBusy, setBulkCreateBusy] = useState(false);
  const [sendConfirmOpen, setSendConfirmOpen] = useState(false);

  const [recent, setRecent] = useState<WebsiteRecent[]>([]);
  const [recentLoading, setRecentLoading] = useState(true);

  // Email form
  const [recipient, setRecipient] = useState("");
  const [serviceId, setServiceId] = useState("");
  const [tone, setTone] = useState("");
  const [instructions, setInstructions] = useState("");
  const [account, setAccount] = useState<number | "">("");
  const [writing, setWriting] = useState(false);
  const [writeMsg, setWriteMsg] = useState<string | null>(null);

  // Override
  const [ovDecision, setOvDecision] = useState<"relevant" | "not_relevant">("relevant");
  const [ovNote, setOvNote] = useState("");
  const [ovBusy, setOvBusy] = useState(false);

  const [editorId, setEditorId] = useState<number | null>(null);

  const loadRecent = useCallback(async () => {
    setRecentLoading(true);
    try {
      setRecent((await api.websiteRecent()).items);
    } catch {
      /* the list is optional */
    } finally {
      setRecentLoading(false);
    }
  }, []);

  const loadBatches = useCallback(async () => {
    try { setBatches((await api.websiteBatches()).items); } catch { /* retain the current view */ }
  }, []);

  const loadBatch = useCallback(async (id: string, restoreInput = false) => {
    const batch = await api.websiteBatch(id);
    setBatchId(batch.id);
    window.localStorage.setItem("onexa.websiteOutreachBatch", batch.id);
    if (restoreInput) setBulkUrls(batch.items.map((item) => item.url).join("\n"));
    setBulkRows(await Promise.all(batch.items.map(async (item) => {
      if (["QUALIFIED", "NO_EMAIL", "REJECTED", "REVIEW"].includes(item.status)) {
        try {
          const result = await api.websiteLead(item.lead_id!);
          return { url: item.url, status: item.status, lead: result.lead, analysis: result.analysis, intelligence: result.intelligence, site: result.site, open_draft: result.open_draft } as WebsiteBatchRow;
        } catch { return { url: item.url, status: "FAILED", error: "Saved lead could not be loaded." } as WebsiteBatchRow; }
      }
      return { url: item.url, status: item.status === "PENDING" ? "FAILED" : item.status, error: item.error } as WebsiteBatchRow;
    })));
      setBatchProgress({ current: batch.processed, total: batch.total, message: batch.status });
    setBulkBusy(batch.status === "RUNNING" || batch.status === "QUEUED");
    if (batch.status !== "RUNNING" && batch.status !== "QUEUED") setBatchJobId(undefined);
    await loadRecent();
  }, [loadRecent]);

  const refreshCurrent = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await loadBatches();
      if (batchId) {
        await loadBatch(batchId);
        const batch = await api.websiteBatch(batchId);
        const leadIds = batch.items.flatMap((item) => item.lead_id != null ? [item.lead_id] : []);
        const { drafts } = await api.drafts(undefined, "WEBSITE-OUTREACH");
        setBulkDrafts(drafts.filter((draft) => leadIds.includes(draft.lead_id) && !["SENT", "CANCELLED"].includes(draft.status)));
      }
      await loadRecent();
    } catch (e) { setError(errMsg(e)); }
    finally { setRefreshing(false); }
  };

  const sender = useDraftSender(() => {
    loadRecent();
    if (batchId) void loadBatch(batchId);
    setSendConfirmOpen(false);
    api.drafts(undefined, "WEBSITE-OUTREACH").then(({ drafts }) => setBulkDrafts((current) => drafts.filter((d) => current.some((old) => old.id === d.id)))).catch(() => undefined);
  });

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const extracted = params.get("extractUrls");
    directoryImport.current = params.get("source") === "directory";
    if (extracted) {
      setBulkUrls(extracted);
      window.history.replaceState({}, "", window.location.pathname);
    }
  }, []);

  useEffect(() => {
    loadRecent();
    loadBatches();
  }, [loadRecent, loadBatches, dataVersion]);

  const batchJob = useJob<WebsiteBatchResult>(batchJobId, (job: Job<WebsiteBatchResult>) => {
    setBulkBusy(false);
    const result = job.result;
    if (result) {
      setBatchId(result.batch_id || batchId);
      if (result.batch_id) window.localStorage.setItem("onexa.websiteOutreachBatch", result.batch_id);
      setBulkRows(result.results);
      setBatchProgress({ current: result.total, total: result.total, message: "Completed" });
      setBatchJobProgress({ current: result.total, total: result.total, message: "Completed" });
      void loadBatches();
      void loadRecent();
    }
  }, () => {
    setBulkBusy(false);
    setError("The website processing job is no longer available. Refresh to load any saved results.");
    if (batchId) void loadBatch(batchId);
  });

  useEffect(() => {
    if (!batchJob.job) return;
    setBatchJobProgress(batchJob.job.progress);
    if (batchJob.job.status === "running" || batchJob.job.status === "queued") return;
    if (batchJob.job.status === "failed") {
      setBulkBusy(false);
      setError(batchJob.job.error || "Website processing failed.");
      return;
    }
    const id = batchJob.job.params.batch_id;
    if (typeof id === "string") {
      void loadBatch(id).then(async () => {
        const result = batchJob.job?.result;
        const recipients = result?.results.filter((row) => row.status === "QUALIFIED" && row.lead?.id).map((row) => row.lead!.id as number) || [];
        if (recipients.length) {
          const { drafts } = await api.drafts(undefined, "WEBSITE-OUTREACH");
          setBulkDrafts(drafts.filter((draft) => recipients.includes(draft.lead_id) && !["SENT", "CANCELLED"].includes(draft.status)));
        }
      });
    }
  }, [batchJob.job, loadBatch]);

  const show = (r: WebsiteResult) => {
    setResult(r);
    setError(null);
    setWriteMsg(null);
    const a = r.analysis;
    setRecipient(r.lead.email || r.site.contacts.emails[0] || "");
    setServiceId(r.intelligence.prospect_assessment?.selected_services?.[0]?.service_id || "");
    setOvDecision(r.intelligence.prospect_assessment?.prospect_suitability === "suitable" ? "not_relevant" : "relevant");
    setOvNote("");
    if (!url) setUrl(r.site.url);
  };

  const analyze = async (withNotes: boolean) => {
    setAnalyzing(true);
    setError(null);
    try {
      show(await api.analyzeWebsite(url, withNotes ? notes : ""));
      loadRecent();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setAnalyzing(false);
    }
  };

  const checkBulk = async () => {
    const entered = bulkUrls.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
    if (!entered.length) return setError("Paste at least one website URL, one per line.");
    const urls: string[] = [];
    const sourceInputIndexByUrl = new Map<string, number>();
    const originalUrlByNormalized = new Map<string, string>();
    const seen = new Set<string>();
    for (const item of entered) {
      const raw = /^https?:\/\//i.test(item) ? item : `https://${item}`;
      try {
        const parsed = new URL(raw);
        if (!['http:', 'https:'].includes(parsed.protocol) || !parsed.hostname.includes('.')) throw new Error();
        const normalized = parsed.toString();
        const key = `${parsed.protocol}//${parsed.host}${parsed.pathname.replace(/\/$/, "")}`.toLowerCase();
        if (!seen.has(key)) { seen.add(key); urls.push(normalized); originalUrlByNormalized.set(normalized, item); sourceInputIndexByUrl.set(normalized, entered.indexOf(item)); }
      } catch { /* invalid URLs are still sent for server validation and row-level errors */
        urls.push(item);
      }
    }
    if (urls.length > 50) return setError("Check at most 50 websites per batch.");
    setBulkBusy(true); setBatchProgress({ current: 0, total: urls.length, message: "Starting checks…" });
    setBatchJobProgress({ current: 0, total: urls.length, message: "Starting checks…" });
    setBulkRows([]); setBulkWriteMessage(""); setError(null);
    try {
      const imported = directoryImport.current ? "directory-import" : null;
      const source = directoryImport.current ? "directory-leads" : "manual";
      const sourceLeads = imported && source === "directory-leads" ? await api.extractorHistory().then(({ items }) => {
        const normalized = new Set(urls.map((value) => { try { const p = new URL(value); return `${p.protocol}//${p.hostname.replace(/^www\./, "")}${p.pathname.replace(/\/$/, "")}`.toLowerCase(); } catch { return value.toLowerCase(); } }));
        return items.filter((item) => { try { const p = new URL(item.company_url); return normalized.has(`${p.protocol}//${p.hostname.replace(/^www\./, "")}${p.pathname.replace(/\/$/, "")}`.toLowerCase()); } catch { return false; } });
      }).catch(() => []) : [];
      const sourceIds: Array<number | null> = urls.map(() => null);
      const originalSources = urls.map((value) => sourceLeads.find((row) => { try { return new URL(row.company_url).hostname.replace(/^www\./, "").toLowerCase() === new URL(value).hostname.replace(/^www\./, "").toLowerCase(); } catch { return false; } })?.company_url || originalUrlByNormalized.get(value) || "");
      const sourceCampaignIds = urls.map(() => "");
      const sourceStatuses = urls.map((value) => sourceLeads.find((row) => { try { return new URL(row.company_url).hostname.replace(/^www\./, "").toLowerCase() === new URL(value).hostname.replace(/^www\./, "").toLowerCase(); } catch { return false; } })?.outreach_status || "");
      const response = await api.analyzeWebsites(urls, source, sourceIds, originalSources, sourceCampaignIds, sourceStatuses);
      setBatchJobId(response.id);
      setBatchId(response.params?.batch_id || response.id);
      window.localStorage.setItem("onexa.websiteOutreachBatch", response.params?.batch_id || response.id || "");
      setBatchProgress(response.progress || { current: 0, total: urls.length, message: "Processing websites…" });
      setBatchJobProgress(response.progress || { current: 0, total: urls.length, message: "Processing websites…" });
      setBulkRows(urls.map((website) => ({ url: website, status: "FAILED", error: "Processing…" })));
      void loadBatches();
    } catch (e) { setError(errMsg(e)); }
    finally { /* the job poll owns the processing state after job creation */ }
  };

  const testUrls = () => {
    const entered = bulkUrls.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
    if (!entered.length) { setError("Paste at least one website URL, one per line."); return; }
    const seen = new Set<string>();
    let invalid = 0;
    for (const item of entered) {
      try {
        const parsed = new URL(/^https?:\/\//i.test(item) ? item : `https://${item}`);
        if (!["http:", "https:"].includes(parsed.protocol) || !parsed.hostname.includes(".")) { invalid++; continue; }
        const key = `${parsed.protocol}//${parsed.host}${parsed.pathname.replace(/\/$/, "")}`.toLowerCase();
        seen.add(key);
      } catch { invalid++; }
    }
    if (seen.size > 50) { setError("Check at most 50 websites per batch."); return; }
    setError(null);
    setBulkWriteMessage(`${seen.size} unique website${seen.size === 1 ? "" : "s"} passed the URL check${invalid ? `; ${invalid} need correction` : ""}. No websites were processed.`);
  };

  const retryWebsite = async (value: string) => {
    setBulkUrls(value);
    setError(null);
    try {
      const batch = batchId ? await api.websiteBatch(batchId).catch(() => null) : null;
      const item = batch?.items.find((entry) => entry.url === value);
      const response = await api.analyzeWebsites([value], batch?.source || "manual", [item?.source_lead_id ?? null], [item?.original_source || value], [item?.source_campaign_id || ""], [item?.source_status || ""]);
      setBatchJobId(response.id);
      setBatchId(response.params?.batch_id || response.id);
      window.localStorage.setItem("onexa.websiteOutreachBatch", response.params?.batch_id || response.id || "");
      setBulkBusy(true);
      setBatchJobProgress(response.progress || { current: 0, total: 1, message: "Retrying website…" });
      setBulkRows([{ url: value, status: "FAILED", error: "Retrying…" }]);
      void loadBatches();
    } catch (e) { setError(errMsg(e)); }
  };

  const relevantRows = bulkRows.filter((row) => row.status === "QUALIFIED" && row.lead && row.analysis);
  const eligibleRows = relevantRows.filter((row) => !!String(row.lead?.email || "").trim());
  const approvedDraftCount = bulkDrafts.filter((draft) => draft.status === "APPROVED").length;
  const visibleBatchRows = useMemo(() => bulkRows.filter((row) => {
    const draft = row.lead ? bulkDrafts.find((item) => item.lead_id === row.lead!.id) : null;
    if (batchFilter === "qualified") return row.status === "QUALIFIED";
    if (batchFilter === "rejected") return row.status === "REJECTED";
    if (batchFilter === "review") return row.status === "REVIEW";
    if (batchFilter === "no-email") return row.status === "NO_EMAIL";
    if (batchFilter === "failed") return row.status === "FAILED";
    if (batchFilter === "draft-ready") return !!draft && draft.status === "APPROVED";
    if (batchFilter === "sent") return !!draft && draft.status === "SENT";
    if (batchFilter === "sending-failed") return !!draft && draft.status === "FAILED";
    return true;
  }), [bulkRows, bulkDrafts, batchFilter]);
  const writeBulk = async () => {
    const targets = eligibleRows.filter((row) => row.lead?.id != null);
    if (!targets.length) return;
    setBulkCreateBusy(true); setBulkWriteMessage(""); setError(null);
    try {
      const result = await api.createWebsiteDraftsBatch({
        lead_ids: targets.map((row) => row.lead!.id as number), tone, instructions,
        service_id: serviceId || undefined,
        sender_account_id: account === "" ? null : account,
      });
      setDraftResults(result.results);
      const saved = await api.drafts(undefined, "WEBSITE-OUTREACH");
      const targetIds = new Set(targets.map((row) => row.lead!.id));
      const drafts = saved.drafts.filter((d) => targetIds.has(d.lead_id));
      setBulkDrafts(drafts.filter((d) => d.status !== "SENT" && d.status !== "CANCELLED"));
      setBulkWriteMessage(`${result.created} new · ${result.existing} existing · ${result.skipped} skipped. Skipped rows show the reason. Review drafts below; only approved drafts can be sent.`);
      if (result.created + result.existing > 0) setReviewOpen(true);
      loadRecent();
    } catch (e) { setError(errMsg(e)); }
    finally { setBulkCreateBusy(false); }
  };

  const write = async () => {
    if (!result) return;
    setWriting(true);
    setError(null);
    setWriteMsg(null);
    try {
      const r = await api.websiteDraft(result.lead.id as number, {
        recipient_email: recipient,
        service_id: serviceId || undefined,
        tone,
        instructions,
        sender_account_id: account === "" ? null : account,
      });
      if (r.existing) setWriteMsg("An email to this company already exists, so it was opened instead of writing a second one.");
      setEditorId(r.draft.id);
      setResult({ ...result, open_draft: { id: r.draft.id, status: r.draft.status } });
      loadRecent();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setWriting(false);
    }
  };

  const override = async (decision: "relevant" | "not_relevant" | null) => {
    if (!result) return;
    setOvBusy(true);
    setError(null);
    try {
      show(await api.overrideWebsite(result.lead.id as number, decision, ovNote));
      loadRecent();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setOvBusy(false);
    }
  };

  const a = result?.analysis;
  const intelligence = result?.intelligence;
  const assessment = intelligence?.prospect_assessment;
  const overrideValue = intelligence?.manual_override;
  const effective = overrideValue?.decision === "relevant" ? "suitable" : overrideValue?.decision === "not_relevant" ? "not_suitable" : assessment?.prospect_suitability;
  const stagesComplete = intelligence?.status === "complete" && Object.values(intelligence.stages || {}).filter((s) => s.status === "succeeded").length >= 4;
  const selectedService = assessment?.selected_services?.find((s) => s.service_id === serviceId) || assessment?.selected_services?.[0];
  const websiteEmails = result?.site.contacts.emails || [];
  const services = refs.options?.services || [];

  return (
    <>
      <PageHeader
        title="Website-Based Smart Outreach"
        description="Analyze imported websites for business relevance, find contact details, review drafts, then send when ready."
      />
      {refs.error && (
        <div className="mb-4">
          <Alert tone="error">{refs.error}</Alert>
        </div>
      )}

      <div className="space-y-6">
        <div className="space-y-6">
          <Card title="1. Process websites" description="Paste websites from Directory Leads or enter them here. Review the results before creating any email drafts.">
            <div className="space-y-3">
                <Field label="Website URLs" htmlFor="w-bulk-urls" hint="Duplicates are removed. Use public http/https websites only.">
                  <textarea id="w-bulk-urls" rows={5} className={inputCls} value={bulkUrls} onChange={(e) => setBulkUrls(e.target.value)} placeholder={'https://company-one.com\ncompany-two.com'} />
              </Field>
              <div className="flex flex-wrap gap-2">
                <Button className="min-w-40 flex-1" onClick={checkBulk} loading={bulkBusy} disabled={!bulkUrls.trim()}>Process Websites</Button>
                <Button variant="secondary" onClick={testUrls} disabled={!bulkUrls.trim() || bulkBusy}>Test URLs</Button>
                <Button variant="ghost" onClick={() => { setBulkUrls(""); setError(null); setBulkWriteMessage(""); }} disabled={!bulkUrls && !bulkWriteMessage && !error}>Clear input</Button>
              </div>
              {bulkWriteMessage && bulkRows.length === 0 && <p role="status" className="text-sm text-slate-600">{bulkWriteMessage}</p>}
              {bulkBusy && <div className="space-y-2" role="status" aria-live="polite">
                <p className="text-xs text-slate-600">Websites processed: {batchJobProgress.current}/{batchJobProgress.total} · {batchJobProgress.message}</p>
                <div className="h-2 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-emerald-600 transition-[width]" style={{ width: `${Math.min(100, (batchJobProgress.current / Math.max(1, batchJobProgress.total)) * 100)}%` }} /></div>
              </div>}
              {batchId && !bulkBusy && <p className="text-xs font-medium text-emerald-700">Processing complete. {bulkRows.filter((r) => r.status === "QUALIFIED").length} relevant · {bulkRows.filter((r) => r.status === "REJECTED").length} not relevant · {bulkRows.filter((r) => r.status === "REVIEW").length} need review · {bulkRows.filter((r) => r.status === "NO_EMAIL").length} no email · {bulkRows.filter((r) => r.status === "FAILED").length} failed.</p>}
            <div className="flex flex-wrap gap-2">
                <Button variant="secondary" onClick={() => void refreshCurrent()} loading={refreshing} disabled={refreshing}>Refresh</Button>
                <Button variant="secondary" onClick={() => setReviewOpen(true)} disabled={!bulkDrafts.length}>Review Emails ({bulkDrafts.length})</Button>
                <Button variant="danger" onClick={() => { setSendConfirmOpen(true); setReviewOpen(false); }} disabled={!bulkDrafts.some((d) => d.status === "APPROVED") || sender.starting || sender.job.running}>Send All Emails ({bulkDrafts.filter((d) => d.status === "APPROVED").length})</Button>
              </div>
              {!!batches.length && <div className="flex items-center gap-2">
                <label htmlFor="website-batch-select" className="text-xs text-slate-600">Previous batches</label>
                <select id="website-batch-select" className={`${inputCls} py-2`} value={batchId || ""} onChange={(e) => { if (e.target.value) { setBatchJobId(undefined); setBatchId(e.target.value); void loadBatch(e.target.value, true); } }}>
                  {batches.map((batch) => <option key={batch.id} value={batch.id}>{formatDate(batch.created_at)} · {batch.emails_found}/{batch.total} emails · {batch.status}</option>)}
                </select>
              </div>}
            </div>
          </Card>

          {a && intelligence && stagesComplete && effective === "suitable" && (
            <Card title="Write the email" description="Uses only facts verified on the website. Review the draft before anything is sent.">
              <div className="space-y-4">
                {result?.open_draft && (
                  <Alert tone="info">
                    This company already has an email ({<StatusBadge status={result.open_draft.status} />}).{" "}
                    <button className="font-semibold underline" onClick={() => setEditorId(result.open_draft!.id)}>
                      Open it
                    </button>
                  </Alert>
                )}
                <Field label="Send to" htmlFor="w-to" hint={websiteEmails.length ? "Addresses found on the website are suggested." : "No email address was found on the website; type one."}>
                  <input id="w-to" list="w-emails" className={inputCls} value={recipient} onChange={(e) => setRecipient(e.target.value)} placeholder="name@company.com" />
                  <datalist id="w-emails">
                    {websiteEmails.map((e) => (
                      <option key={e} value={e} />
                    ))}
                  </datalist>
                </Field>
                <Field label="Service to offer" htmlFor="w-service" hint={selectedService ? `Prompt 3 recommendation: ${selectedService.reason}` : "Choose a service manually."}>
                  <select id="w-service" className={inputCls} value={serviceId} onChange={(e) => setServiceId(e.target.value)}>
                    <option value="">— choose a service —</option>
                    {services.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.id}. {s.category}
                        {assessment?.selected_services?.some((selected) => selected.service_id === s.id) ? " (recommended)" : ""}
                      </option>
                    ))}
                  </select>
                </Field>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Tone" htmlFor="w-tone">
                    <select id="w-tone" className={inputCls} value={tone} onChange={(e) => setTone(e.target.value)}>
                      {TONES.map((t) => (
                        <option key={t.key} value={t.key}>
                          {t.label}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label="Send from" htmlFor="w-account">
                    <select id="w-account" className={inputCls} value={account} onChange={(e) => setAccount(e.target.value ? Number(e.target.value) : "")}>
                      <option value="">Default account</option>
                      {refs.accounts.map((x) => (
                        <option key={x.id} value={x.id} disabled={!x.is_active}>
                          {accountLabel(x)}
                        </option>
                      ))}
                    </select>
                  </Field>
                </div>
                <Field label="Extra instructions (optional)" htmlFor="w-instr" hint='e.g. "Mention we can start with one small project".'>
                  <input id="w-instr" className={inputCls} value={instructions} maxLength={1000} onChange={(e) => setInstructions(e.target.value)} />
                </Field>
            <Button className="w-full" onClick={write} loading={writing} disabled={!recipient.trim()}>
                  ✎ Write email
                </Button>
                {writeMsg && <Alert tone="info">{writeMsg}</Alert>}
              </div>
            </Card>
          )}

          {a && intelligence && (
            <Card title="Your decision" description="Your decision is saved separately and takes priority for outreach without changing the AI assessment.">
              {overrideValue ? (
                <div className="space-y-3 text-sm">
                  <p>
                    You marked this company as <DecisionBadge decision={overrideValue.decision} /> on {formatDate(overrideValue.at)}: “{overrideValue.note}”. Prompt 3 assessed it as{" "}
                    <strong>{assessment?.prospect_suitability || "pending"}</strong>.
                  </p>
                  <Button variant="secondary" onClick={() => override(null)} loading={ovBusy}>
                    Remove my decision (use the AI’s)
                  </Button>
                </div>
              ) : (
                <div className="space-y-3">
                  <Field label="Mark this company as" htmlFor="ov-dec">
                    <select id="ov-dec" className={inputCls} value={ovDecision} onChange={(e) => setOvDecision(e.target.value as "relevant" | "not_relevant")}>
                      <option value="relevant">Relevant — I want to contact them</option>
                      <option value="not_relevant">Not relevant — don’t contact them</option>
                    </select>
                  </Field>
                  <Field label="Reason (required)" htmlFor="ov-note">
                    <input id="ov-note" className={inputCls} value={ovNote} maxLength={500} placeholder="e.g. They told us they are planning an extension" onChange={(e) => setOvNote(e.target.value)} />
                  </Field>
                  <Button variant="secondary" onClick={() => override(ovDecision)} loading={ovBusy} disabled={ovNote.trim().length < 3}>
                    Save my decision
                  </Button>
                </div>
              )}
            </Card>
          )}
        </div>

        <div className="min-w-0 space-y-6">
          {error && (
            <Alert tone="error" onClose={() => setError(null)}>
              {error}
            </Alert>
          )}

          {bulkRows.length > 0 && <Card title={`2. Review website results${batchId ? ` · ${batchId.slice(0, 8)}` : ""}`} description={`${bulkRows.filter((r) => r.status === "QUALIFIED").length} relevant · ${bulkRows.filter((r) => r.status === "REJECTED").length} not relevant · ${bulkRows.filter((r) => r.status === "REVIEW").length} need review · ${bulkRows.filter((r) => r.status === "NO_EMAIL").length} no email · ${bulkRows.filter((r) => r.status === "FAILED").length} failed`} actions={<>
            <select aria-label="Filter website results" className="rounded-lg border border-slate-300 px-3 py-2 text-sm" value={batchFilter} onChange={(e) => setBatchFilter(e.target.value)}>
              <option value="qualified">Relevant</option><option value="rejected">Not relevant</option><option value="review">Insufficient information</option><option value="draft-ready">Draft ready</option><option value="sent">Sent</option><option value="sending-failed">Sending failed</option><option value="no-email">No email found</option><option value="failed">Failed website checks</option><option value="all">All batch results</option>
            </select>
            <Button variant="secondary" onClick={() => setReviewOpen(true)} disabled={!bulkDrafts.length}>Review / edit ({bulkDrafts.length})</Button>
            <Button variant="danger" onClick={() => { setSendConfirmOpen(true); setReviewOpen(false); }} disabled={!approvedDraftCount || sender.starting || sender.job.running}>Send approved ({approvedDraftCount})</Button>
            <Button onClick={writeBulk} loading={bulkCreateBusy} disabled={!eligibleRows.length}>Generate drafts ({eligibleRows.length})</Button>
          </>}>
            {bulkWriteMessage && <Alert tone="info">{bulkWriteMessage}</Alert>}
            <Field label="Service to offer for drafts" htmlFor="w-bulk-service" hint="Choose one service for this batch; an individual website recommendation is used when available if left blank.">
              <select id="w-bulk-service" className={inputCls} value={serviceId} onChange={(e) => setServiceId(e.target.value)}>
                <option value="">Use website recommendation, or a general offer if none exists</option>
                {services.map((service) => <option key={service.id} value={service.id}>{service.id}. {service.category}</option>)}
              </select>
            </Field>
            <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
              {visibleBatchRows.map((row, i) => {
                const id = row.lead?.id as number | undefined;
                const draft = row.lead ? bulkDrafts.find((item) => item.lead_id === id) : null;
                const statusLabel = row.status === "QUALIFIED" ? "RELEVANT" : row.status === "REJECTED" ? "NOT RELEVANT" : row.status === "REVIEW" ? "INSUFFICIENT INFORMATION" : row.status === "NO_EMAIL" ? "NO EMAIL FOUND" : row.status === "FAILED" ? "FAILED - RETRY" : row.status;
                return <div key={`${row.url}-${i}`} className="flex flex-wrap items-center gap-3 px-3 py-2.5 text-sm">
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium text-brand-900">{row.lead?.business_name || row.analysis?.business_identity.business_name || row.url}</p>
                    <a className="break-all text-xs text-brand-700 hover:underline" href={websiteHref(row.url)} target="_blank" rel="noreferrer">{row.url}</a>
                    {row.lead?.email && <p className="text-xs text-slate-600">{row.lead.email}</p>}
                    {row.error && <p className="text-xs text-rose-700">{row.error}</p>}
                    {draftResults.find((item) => item.lead_id === id && item.status === "skipped")?.reason && <p className="text-xs text-amber-700">Draft skipped: {draftResults.find((item) => item.lead_id === id && item.status === "skipped")?.reason}</p>}
                  </div>
                  <Badge value={statusLabel} />
                  <Badge value={draft?.status || (row.status === "QUALIFIED" ? "NO DRAFT" : "—")} />
                  {draft && <Button variant="secondary" className="px-2 py-1 text-xs" onClick={() => setEditorId(draft.id)}>Review / edit</Button>}
                  {row.status === "FAILED" && <Button variant="secondary" className="px-2 py-1 text-xs" onClick={() => { setBulkUrls(row.url); void retryWebsite(row.url); }}>Retry</Button>}
                </div>;
              })}
              {visibleBatchRows.length === 0 && <p className="px-3 py-5 text-sm text-slate-500">No results match this filter.</p>}
            </div>
          </Card>}
          {bulkDrafts.length > 0 && <Modal open={reviewOpen} title={`Review emails (${bulkDrafts.length})`} onClose={() => setReviewOpen(false)}>
            <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
              {bulkDrafts.map((draft) => <button key={draft.id} className="block w-full px-3 py-3 text-left hover:bg-slate-50" onClick={() => { setEditorId(draft.id); }}>
                <p className="font-medium text-brand-900">{draft.business_name || draft.recipient_name}</p>
                <p className="text-xs text-slate-600">{draft.recipient_email} · {draft.subject}</p>
                <p className="mt-1 text-xs text-slate-500">{draft.status}</p>
              </button>)}
            </div>
            {sender.error && <div className="mt-3"><Alert tone="error">{sender.error}</Alert></div>}
            <JobPanel job={sender.job.job} error={sender.job.error} title="Bulk email sending" />
            {sender.result && <div className="mt-3"><SendResultCard result={sender.result} /></div>}
            {approvedDraftCount > 0 ? <Button className="mt-4 w-full sm:w-auto" variant="danger" onClick={() => { setSendConfirmOpen(true); setReviewOpen(false); }}>Send approved emails ({approvedDraftCount})</Button> : <p className="mt-4 text-sm text-slate-500">Open an email to review it and mark it ready. The send button will appear here once a draft is approved.</p>}
          </Modal>}
          <SendConfirmModal
            drafts={sendConfirmOpen ? bulkDrafts.filter((d) => d.status === "APPROVED") : null}
            accounts={refs.accounts}
            dryRun={sender.dryRun}
            onCancel={() => setSendConfirmOpen(false)}
            onRemove={(id) => setBulkDrafts((items) => items.filter((d) => d.id !== id))}
            onConfirm={(ids) => { setSendConfirmOpen(false); void sender.start(ids); }}
          />

          {!a && !analyzing && bulkRows.length === 0 && (
            <Card>
              <p className="text-sm text-slate-500">Paste links or import them from Directory Leads, then process the websites to find email addresses. Review and send are separate steps.</p>
            </Card>
          )}

          {a && intelligence && result && (
            <Card
              title={`2. Business research: ${a.business_identity.business_name || result.lead.business_name || result.site.url}`}
              description={
                <>
                  <a href={websiteHref(result.site.final_url || result.site.url)} target="_blank" rel="noreferrer" className="text-brand-700 hover:underline">
                    {result.site.final_url || result.site.url}
                  </a>{" "}
                  · analysed {formatDate(result.analyzed_at)}
                </>
              }
            >
              <div className="space-y-4 text-sm">
                <div className="rounded-lg border border-slate-200 p-3">
                  <p className="font-semibold text-brand-900">Prompt 1 · Research only</p>
                  <p className="mt-1">{a.business_understanding.description || "No business description was verified."}</p>
                  <dl className="mt-3 grid gap-2 sm:grid-cols-2">
                    <div><dt className="text-xs text-slate-500">Industry / model</dt><dd>{[a.business_identity.industry, a.business_identity.business_model].filter(Boolean).join(" · ") || "Unknown"}</dd></div>
                    <div><dt className="text-xs text-slate-500">Location / service area</dt><dd>{[a.business_identity.location, ...(a.business_understanding.service_area || [])].filter(Boolean).join(" · ") || "Unknown"}</dd></div>
                    <div><dt className="text-xs text-slate-500">Services</dt><dd>{a.business_understanding.main_services.join(", ") || "Unknown"}</dd></div>
                    <div><dt className="text-xs text-slate-500">Target customers</dt><dd>{a.business_understanding.target_customers.join(", ") || "Unknown"}</dd></div>
                    <div><dt className="text-xs text-slate-500">Website status</dt><dd>{a.business_identity.website_status}</dd></div>
                    <div><dt className="text-xs text-slate-500">Confidence</dt><dd>{a.research_quality.confidence} · {a.research_quality.research_complete ? "research complete" : "research incomplete"}</dd></div>
                  </dl>
                </div>

                {!stagesComplete && (
                  <div className="space-y-3 rounded-lg bg-slate-50 p-3">
                    <p className="font-medium text-amber-800">Analysis is incomplete. Email drafting stays blocked until all stages succeed.</p>
                    {intelligence.error && <p className="text-xs text-slate-600">{intelligence.error}</p>}
                    {Object.entries(intelligence.stages || {}).map(([stage, detail]) => <p key={stage} className="text-xs text-slate-600">{stage.replaceAll("_", " ")}: {detail.status}{detail.error ? ` — ${detail.error}` : ""} (attempts: {detail.attempts || 0})</p>)}
                    <p className="text-xs text-slate-500">Add any relevant context below, then retry the research stages.</p>
                    <Field label="What you know about this company" htmlFor="w-notes">
                      <textarea id="w-notes" rows={3} className={inputCls} value={notes} maxLength={2000} onChange={(e) => setNotes(e.target.value)} placeholder="e.g. They build custom homes in Dayton and do their own permit drawings." />
                    </Field>
                    <div className="flex flex-wrap gap-2">
                      <Button variant="secondary" onClick={() => analyze(true)} loading={analyzing} disabled={!notes.trim()}>
                        Analyze again with my notes
                      </Button>
                      <Button variant="ghost" onClick={() => analyze(false)} loading={analyzing}>
                        Retry website
                      </Button>
                    </div>
                  </div>
                )}

                {(a.digital_presence.website_features.length > 0 || a.digital_presence.customer_interaction_features.length > 0 || a.digital_presence.observed_limitations.length > 0) && <p><strong>Digital presence:</strong> {[...a.digital_presence.website_features, ...a.digital_presence.customer_interaction_features, ...a.digital_presence.observed_limitations].join(" · ")}</p>}
                <div className="grid gap-2 sm:grid-cols-3">
                  <p><strong>Observable processes:</strong> {a.technology_research.observable_processes.join(" · ") || "Unknown"}</p>
                  <p><strong>Potential technology opportunities:</strong> {a.technology_research.potential_technology_opportunities.join(" · ") || "Unknown"}</p>
                  <p><strong>Unknown information:</strong> {[...a.technology_research.unknown_information, ...a.research_quality.missing_information].join(" · ") || "None reported"}</p>
                </div>
                {a.evidence.length > 0 && (
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Research evidence</p>
                    <ul className="mt-1 space-y-1.5">
                      {a.evidence.map((e, i) => (
                        <li key={i} className="border-l-2 border-brand-200 pl-3">
                          <span>{e.finding}</span>{" "}
                          <span className="text-xs text-slate-400">{e.evidence_type} · {e.source}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {(result.site.contacts.emails.length > 0 || result.site.contacts.phones.length > 0) && (
                  <p className="text-xs text-slate-600">
                    Public contacts found: {[...result.site.contacts.emails, ...result.site.contacts.phones].join(" · ")}
                  </p>
                )}
                <div className="grid gap-3 md:grid-cols-2">
                  {(["website_digital", "automation"] as const).map((kind) => {
                    const part = intelligence.opportunities?.[kind];
                    return <section key={kind} className="rounded-lg border border-slate-200 p-3"><h3 className="font-semibold text-brand-900">Prompt 2 · {kind === "website_digital" ? "Website / digital opportunities" : "Automation opportunities"}</h3><p className="text-xs text-slate-500">Status: {part?.assessment_status || "incomplete"}</p><ul className="mt-2 list-disc space-y-2 pl-4">{(part?.opportunities || []).map((op, i) => <li key={i}><strong>{op.opportunity}</strong>{op.basis && <span>: {op.basis}</span>}<ul className="list-disc pl-4 text-xs text-slate-500">{op.evidence.map((item, j) => <li key={j}>{item.finding} ({item.evidence_type})</li>)}</ul></li>)}</ul>{!part?.opportunities?.length && <p className="mt-1 text-slate-500">No supported opportunities returned.</p>}</section>;
                  })}
                </div>
                <section className="rounded-lg border border-slate-200 p-3">
                  <h3 className="font-semibold text-brand-900">Prompt 3 · Final prospect assessment</h3>
                  {assessment ? <><Alert tone={effective ? DECISION_TEXT[effective].tone : "warning"} title={`Suitability: ${effective ? DECISION_TEXT[effective].title : "Pending"}`}><p>{assessment.rationale}</p><p className="mt-1 text-xs">Score: {assessment.suitability_score}/100</p>{overrideValue && <p className="mt-1 font-medium">Manual override saved; AI assessment remains {assessment.prospect_suitability}.</p>}</Alert><p className="mt-2"><strong>Selected services:</strong> {assessment.selected_services.map((s) => `${s.service_id}: ${s.reason}`).join(" · ") || "None selected"}</p><p className="mt-1"><strong>Unknowns:</strong> {assessment.unknowns.join(" · ") || "None reported"}</p></> : <p>Waiting for both Prompt 2 assessments to succeed.</p>}
                </section>

                <details className="text-xs text-slate-500">
                  <summary className="cursor-pointer">Pages read ({result.site.pages.length})</summary>
                  <ul className="mt-1 list-disc pl-4">
                    {result.site.pages.map((p) => (
                      <li key={p.url} className="break-all">
                        {p.url} {p.title && `— ${p.title}`}
                      </li>
                    ))}
                    {result.site.failed_pages.map((p) => (
                      <li key={p.url} className="break-all text-slate-400">
                        {p.url} — not available ({p.error})
                      </li>
                    ))}
                  </ul>
                </details>
              </div>
            </Card>
          )}

          <details className="rounded-xl border border-slate-200 bg-white p-4 shadow-card">
            <summary className="cursor-pointer font-semibold text-brand-900">Recent business analyses ({recent.length})</summary>
            <div className="mt-3">
            <DataTable<WebsiteRecent>
              testId="website-recent"
              rows={recent}
              rowKey={(r) => r.lead_id}
              loading={recentLoading}
              onRowClick={(r) =>
                api
                  .websiteLead(r.lead_id)
                  .then((x) => {
                    setUrl(x.site.url);
                    show(x);
                  })
                  .catch((e) => setError(errMsg(e)))
              }
              emptyMessage="No websites analysed yet."
              columns={[
                {
                  key: "business_name",
                  header: "Company",
                  render: (r) => (
                    <div className="min-w-0">
                      <p className="font-medium text-slate-900">{r.business_name || "—"}</p>
                      <p className="break-all text-xs text-slate-500">{r.website.replace(/^https?:\/\//, "").replace(/\/$/, "")}</p>
                    </div>
                  ),
                },
                {
                  key: "effective_decision",
                  header: "Decision",
                  render: (r) => (
                    <span className="flex flex-wrap items-center gap-1">
                      <Badge value={r.stage_status !== "complete" ? "incomplete · review" : r.effective_decision.replaceAll("_", " ")} />
                      {r.overridden && <span className="text-xs text-slate-500">(your decision)</span>}
                    </span>
                  ),
                },
                { key: "recommended_service", header: "Prompt 3 service" },
                {
                  key: "open_draft",
                  header: "Email",
                  value: (r) => (r.email_sent ? "sent" : r.open_draft?.status || ""),
                  render: (r) =>
                    r.email_sent ? (
                      <Badge value="Sent" />
                    ) : r.open_draft ? (
                      <button
                        className="underline"
                        onClick={(e) => {
                          e.stopPropagation();
                          setEditorId(r.open_draft!.id);
                        }}
                      >
                        <StatusBadge status={r.open_draft.status} />
                      </button>
                    ) : (
                      <span className="text-slate-400">—</span>
                    ),
                },
                { key: "analyzed_at", header: "Analysed", render: (r) => formatDate(r.analyzed_at) },
              ]}
            />
            </div>
          </details>
        </div>
      </div>

      <DraftEditor draftId={editorId} onClose={() => setEditorId(null)} onChanged={() => { void loadRecent(); if (batchId) void loadBatch(batchId); }} onSendNow={(draft) => { setEditorId(null); setSendConfirmOpen(true); setBulkDrafts((current) => current.some((x) => x.id === draft.id) ? current : [...current, draft]); }} accounts={refs.accounts} proposals={refs.proposals} recipientTypes={[]} showSendNow />
    </>
  );
}
