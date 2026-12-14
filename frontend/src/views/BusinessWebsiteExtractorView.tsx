"use client";

import { useEffect, useMemo, useState } from "react";
import { Alert, Button, Card, Field, inputCls, PageHeader, ProgressBar, Tabs } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import type { ExtractorJob, ExtractorHistoryItem } from "@/lib/types";

const errorText = (e: unknown) => e instanceof ApiError ? e.message : String(e);
const DEMO_DIRECTORY_URL = "https://directory.onexa.test/search?q=sample";

export default function BusinessWebsiteExtractorView() {
  const [section, setSection] = useState("extension");
  const [url, setUrl] = useState(DEMO_DIRECTORY_URL);
  const [job, setJob] = useState<ExtractorJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [handoffBusy, setHandoffBusy] = useState(false);
  const [history, setHistory] = useState<ExtractorHistoryItem[]>([]);
  const [importText, setImportText] = useState("");
  const [selectedUrls, setSelectedUrls] = useState<Set<string>>(new Set());
  const [removedUrls, setRemovedUrls] = useState<Set<string>>(new Set());
  const [importMessage, setImportMessage] = useState("");
  const [extensionError, setExtensionError] = useState("");
  const [importDiagnostics, setImportDiagnostics] = useState({ duplicate: 0, rejected: 0, sourceExcluded: 0 });
  const eligibleUrls = useMemo(() => job?.stats.results.filter(r => !r.is_duplicate).map(r => r.company_url) || [], [job]);
  const normalizedManualUrls = useMemo(() => {
    const seen = new Set<string>();
    const output: string[] = [];
    let duplicate = 0;
    let rejected = 0;
    let sourceExcluded = 0;
    let rawValues: string[] = [];
    try {
      const parsedPayload = JSON.parse(importText);
      if (parsedPayload?.source === "onexa-chrome-extension" && Array.isArray(parsedPayload.urls)) {
        rawValues = parsedPayload.urls;
        sourceExcluded = Number(parsedPayload.excludedCount || 0);
      } else rawValues = importText.split(/[\r\n\t ,]+/);
    } catch { rawValues = importText.split(/[\r\n\t ,]+/); }
    for (const rawValue of rawValues) {
      const raw = String(rawValue || "").trim();
      if (!raw) continue;
      try {
        const parsed = new URL(/^https?:\/\//i.test(raw) ? raw : `https://${raw}`);
        const host = parsed.hostname.toLowerCase().replace(/^www\./, "");
        const blockedHosts = ["facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com", "youtube.com", "youtu.be", "pinterest.com", "tiktok.com", "threads.net", "houzz.com"];
        if (!['http:', 'https:'].includes(parsed.protocol) || !host.includes(".") || host === "localhost" || host.endsWith(".local") || blockedHosts.some(blocked => host === blocked || host.endsWith(`.${blocked}`)) || host.includes("directory") || parsed.pathname.replace(/\/+$/, "") !== "") { rejected++; continue; }
        parsed.hash = "";
        parsed.search = "";
        const normalized = `${parsed.protocol}//${host}/`;
        const key = normalized.toLowerCase();
        if (!seen.has(key)) { seen.add(key); output.push(normalized); } else duplicate++;
      } catch { rejected++; }
    }
    return { urls: output, duplicate, rejected, sourceExcluded };
  }, [importText]);
  const visibleImportedUrls = normalizedManualUrls.urls.filter(value => !removedUrls.has(value));
  const duplicateCount = importDiagnostics.duplicate + normalizedManualUrls.duplicate;
  const rejectedCount = importDiagnostics.rejected + normalizedManualUrls.rejected;
  const sourceExcludedCount = importDiagnostics.sourceExcluded + normalizedManualUrls.sourceExcluded;
  const selectedCount = visibleImportedUrls.filter(value => selectedUrls.has(value)).length;

  useEffect(() => { api.extractorHistory().then(({ items }) => setHistory(items)).catch(() => undefined); }, []);
  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.status)) return;
    const timer = window.setInterval(() => api.extractorJob(job.id).then(setJob).catch(e => setError(errorText(e))), 1000);
    return () => window.clearInterval(timer);
  }, [job?.id, job?.status]);

  const start = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setError(""); setJob(null);
    try {
      const started = await api.startExtractor(url.trim()); setJob(started);
    } catch (err) { setError(errorText(err)); }
    finally { setBusy(false); }
  };

  const continueToOutreach = async () => {
    const handoffUrls = section === "extension" ? visibleImportedUrls.filter(value => selectedUrls.has(value)) : eligibleUrls;
    if (!handoffUrls.length) return;
    setHandoffBusy(true); setError("");
    try {
      if (section === "extension") {
        // Extension imports are not extractor DB records. Website Outreach's
        // existing batch analyzer owns validation, normalization and review.
        window.location.assign(`/website-outreach?source=directory&extractUrls=${encodeURIComponent(handoffUrls.join("\n"))}`);
      } else {
        await api.markExtractorOutreach(handoffUrls);
        window.location.assign(`/website-outreach?source=directory&extractUrls=${encodeURIComponent(handoffUrls.join("\n"))}`);
      }
    } catch (err) { setError(errorText(err)); setHandoffBusy(false); }
  };

  const exportCsv = () => api.exportExtractorCsv(job?.run_id).catch(err => setError(errorText(err)));
  const progress = job?.progress;

  return <div className="space-y-6">
    <PageHeader title="Directory leads" description="Collect public company website links from permitted business directories, then review them in Website Outreach." />
    <Tabs active={section} onChange={setSection} tabs={[{ id: "extension", label: "Directory Website Extractor" }, { id: "server", label: "Local demo extractor" }]} />
    {section === "extension" ? <>
      <Alert tone="info" title="Extract from the directory page open in Chrome">Open a public directory search page, run the Onexa Chrome extension, and paste its JSON or URL list below. The extension reads only visible links on the current tab; it does not bypass sign-in, CAPTCHA, paywalls, or anti-bot controls. No real directory adapter is permission-verified yet, so extension results are unverified candidates until reviewed.</Alert>
      {extensionError && <Alert tone="warning" title="Extension import">{extensionError}</Alert>}
      {importMessage && <Alert tone="success" title="Import updated">{importMessage}</Alert>}
      <Card title="Directory Website Extractor" description="Review official-site candidates returned by the extension or paste URLs manually. No email is sent during import.">
        <div className="space-y-4">
          <Field label="Supported directory search URL (reference only)" htmlFor="extension-directory-url" hint="The extension works on the active tab; this field is not fetched by the CRM.">
            <input id="extension-directory-url" className={inputCls} type="url" value={url} onChange={e => setUrl(e.target.value)} placeholder="https://directory.example/search?..." />
          </Field>
          <Field label="Paste extension output or website URLs" htmlFor="extension-import" hint="Only business homepage URLs are kept. Internal paths (such as /membership, /contact, or /job-board), social, directory, localhost, and duplicate links are excluded.">
            <textarea id="extension-import" rows={7} className={inputCls} value={importText} onChange={e => { const text = e.target.value; setImportText(text); setRemovedUrls(new Set()); setSelectedUrls(new Set()); setImportMessage(""); try { const payload = JSON.parse(text); if (payload?.source === "onexa-chrome-extension" && Array.isArray(payload.urls)) setImportDiagnostics({ duplicate: Number(payload.duplicatesRemoved || 0), rejected: 0, sourceExcluded: Number(payload.excludedCount || 0) }); else setImportDiagnostics({ duplicate: 0, rejected: 0, sourceExcluded: 0 }); } catch { setImportDiagnostics({ duplicate: 0, rejected: 0, sourceExcluded: 0 }); } }} placeholder={'Paste extension JSON or URLs here\nhttps://company.example'} />
          </Field>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={async () => {
              try {
                const text = await navigator.clipboard.readText();
                if (!text.trim()) throw new Error("Clipboard is empty.");
                setImportDiagnostics({ duplicate: 0, rejected: 0, sourceExcluded: 0 });
                setImportText(current => current ? `${current}\n${text}` : text);
                setExtensionError("");
              } catch (e) { setExtensionError(e instanceof Error ? e.message : "Clipboard access was denied. Paste the extension output manually."); }
            }}>Paste copied extension results</Button>
            <Button variant="secondary" onClick={() => { setImportText(""); setSelectedUrls(new Set()); setRemovedUrls(new Set()); setImportMessage(""); }}>Clear list</Button>
          </div>
        </div>
      </Card>
      <Card title="Review extracted websites" description="Select only official business website candidates you intend to analyze. Website Outreach will perform its normal relevance checks and review steps.">
        <div className="mb-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
          {[ ["Extracted", visibleImportedUrls.length], ["Selected", selectedCount], ["Duplicates", duplicateCount], ["Rejected", rejectedCount + sourceExcludedCount] ].map(([label, value]) => <div key={label} className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">{label}</p><p className="mt-1 text-xl font-semibold text-brand-900">{value}</p></div>)}
        </div>
        {visibleImportedUrls.length === 0 ? <p className="rounded-lg bg-slate-50 p-5 text-sm text-slate-500">No website URLs to review yet. Use the extension on a supported directory page or paste URLs manually.</p> : <div className="max-h-80 overflow-auto rounded-lg border border-slate-200">
          <div className="flex items-center justify-between border-b bg-slate-50 px-3 py-2 text-xs"><label className="flex items-center gap-2"><input type="checkbox" checked={selectedCount === visibleImportedUrls.length && selectedCount > 0} onChange={e => setSelectedUrls(e.target.checked ? new Set(visibleImportedUrls) : new Set())} />Select all</label><span>{visibleImportedUrls.length} URLs</span></div>
          <ul className="divide-y divide-slate-100">{visibleImportedUrls.map(value => <li key={value} className="flex items-center gap-3 px-3 py-2 text-sm"><input type="checkbox" checked={selectedUrls.has(value)} onChange={e => setSelectedUrls(current => { const next = new Set(current); if (e.target.checked) next.add(value); else next.delete(value); return next; })} aria-label={`Select ${value}`} /><a className="min-w-0 flex-1 break-all text-brand-700 hover:underline" href={value} target="_blank" rel="noreferrer">{value}</a><button type="button" className="text-xs text-rose-700 hover:underline" onClick={() => { setRemovedUrls(current => new Set(current).add(value)); setSelectedUrls(current => { const next = new Set(current); next.delete(value); return next; }); }}>Remove</button></li>)}</ul>
        </div>}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <Button onClick={continueToOutreach} loading={handoffBusy} disabled={!selectedCount}>Send Selected URLs to Website Outreach ({selectedCount})</Button>
          <span className="text-xs text-slate-500">This opens the existing Website Outreach workflow; sending remains disabled until its normal review/confirmation steps.</span>
        </div>
      </Card>
    </> : <>
    <Alert tone="warning" title="Only the built-in directory demo is enabled">At the moment, the extractor runs against local sample pages and accepts {DEMO_DIRECTORY_URL}. Other directory URLs are rejected because no permitted live-directory adapter is enabled yet. Houzz is disabled until access is authorized.</Alert>
    {error && <Alert tone="error" title="Could not complete the request">{error}</Alert>}
    <Card title="Start an extraction" description="Run the built-in directory sample. Live directories need an enabled, permitted adapter.">
      <form className="space-y-4" onSubmit={start}>
        <Field label="Business directory search URL" htmlFor="extractor-url" hint="Use the built-in sample URL to confirm the extractor and results flow are working.">
          <input id="extractor-url" className={inputCls} type="url" required value={url} onChange={e => setUrl(e.target.value)} placeholder={DEMO_DIRECTORY_URL} />
        </Field>
        <Button type="submit" loading={busy || !!(job && ["queued", "running"].includes(job.status))}>Start Extraction</Button>
      </form>
    </Card>
    {history.length > 0 && <Card title="Saved extraction history" description="Previously found URLs and whether they were passed into Website Outreach."><div className="max-h-56 space-y-2 overflow-y-auto">{history.map(item => <div key={item.company_url} className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2 text-sm"><a className="break-all text-brand-700 hover:underline" href={item.company_url} target="_blank" rel="noreferrer">{item.company_url}</a><span className="shrink-0 text-xs text-slate-500">{item.outreach_status.replaceAll("_", " ")}</span></div>)}</div><div className="mt-4"><Button variant="secondary" onClick={() => api.exportExtractorCsv().catch(err => setError(errorText(err)))}>Export all history to CSV</Button></div></Card>}
    {job && <>
      <Card title="Extraction progress" description={job.progress.message || "Preparing extraction"}>
        <div className="mb-4"><ProgressBar current={progress?.current || 0} total={progress?.total || 0} /></div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          {[["Profiles inspected", job.stats.profiles_inspected], ["Eligible URLs found", job.stats.eligible_urls_found], ["Duplicates skipped", job.stats.duplicate_urls_skipped], ["No website", job.stats.profiles_without_website], ["Failed profiles", job.stats.failed_profiles]].map(([label, value]) => <div key={label} className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">{label}</p><p className="mt-1 text-xl font-semibold text-brand-900">{value}</p></div>)}
        </div>
        <p className="mt-4 text-sm text-slate-600">Status: <span className="font-semibold capitalize">{job.status}</span>{job.error ? ` — ${job.error}` : ""}</p>
      </Card>
      <Card title="Company website URLs" description="Only eligible official website URLs are shown. No profile details are collected.">
        <div className="max-h-72 space-y-2 overflow-y-auto rounded-lg border border-slate-200 p-3">
          {eligibleUrls.length ? eligibleUrls.map(item => <a key={item} href={item} target="_blank" rel="noreferrer" className="block break-all text-sm text-brand-700 hover:underline">{item}</a>) : <p className="text-sm text-slate-500">URLs will appear here as profiles are processed.</p>}
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button variant="secondary" disabled={!job.stats.results.length} onClick={exportCsv}>Export CSV</Button>
          <Button onClick={continueToOutreach} loading={handoffBusy} disabled={!eligibleUrls.length || job.status !== "succeeded"}>Continue to Website Outreach ({eligibleUrls.length})</Button>
        </div>
      </Card>
    </>}
    </>}
  </div>;
}







