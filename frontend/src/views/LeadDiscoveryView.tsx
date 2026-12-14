"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { websiteHref } from "@/lib/format";
import type { Lead } from "@/lib/types";
import { Alert, Button, Card, Field, inputCls, PageHeader } from "@/components/ui";
import CampaignSetupView from "./CampaignSetupView";

const SECTIONS = [
  { id: "WITH_WEBSITE_EMAIL", label: "Businesses With Websites", desc: "Website and email both available." },
  { id: "WITHOUT_WEBSITE_EMAIL", label: "Businesses Without Websites", desc: "Email available; no valid website URL." },
  { id: "WEBSITE_ONLY", label: "Website Only", desc: "Website available; no email." },
  { id: "DISCARDED_NO_WEBSITE_EMAIL", label: "Discarded", desc: "No valid website URL and no email." },
] as const;
const PENDING_CAMPAIGN_KEY = "onexa.pending-discovery-campaign";

export default function LeadDiscoveryView() {
  const router = useRouter();
  const pendingCampaignHandled = useRef(false);
  const [section, setSection] = useState<string>("WITH_WEBSITE_EMAIL");
  const [leads, setLeads] = useState<Lead[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [drafts, setDrafts] = useState<any[]>([]);
  const [accounts, setAccounts] = useState<any[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [query, setQuery] = useState("");
  const [accountId, setAccountId] = useState("");
  const [draftChannel, setDraftChannel] = useState<"WEBSITE" | "EMAIL">("EMAIL");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [clearingWebsiteOnly, setClearingWebsiteOnly] = useState(false);
  const [message, setMessage] = useState("");
  const [campaignStep, setCampaignStep] = useState(false);
  const [campaignLeads, setCampaignLeads] = useState<Lead[]>([]);
  const [campaignLeadIds, setCampaignLeadIds] = useState<number[]>([]);
  const [campaignSearchCriteria, setCampaignSearchCriteria] = useState<{ keyword?: string; state?: string; county?: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const [leadData, websiteDrafts, emailDrafts, accountData] = await Promise.all([
        api.discoveryLeads(section, query),
        api.discoveryDrafts("WEBSITE"),
        api.discoveryDrafts("EMAIL"),
        api.accounts(),
      ]);
      setLeads(leadData.leads);
      setCounts(leadData.counts);
      setDrafts([...websiteDrafts.drafts, ...emailDrafts.drafts]);
      setAccounts(accountData.accounts.filter((account: any) => account.is_active));
      setError("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }, [section, query]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => { setSelected([]); }, [section, query, draftChannel]);

  useEffect(() => {
    if (pendingCampaignHandled.current || new URLSearchParams(window.location.search).get("campaignSetup") !== "1") return;
    pendingCampaignHandled.current = true;
    const raw = sessionStorage.getItem(PENDING_CAMPAIGN_KEY);
    sessionStorage.removeItem(PENDING_CAMPAIGN_KEY);
    router.replace("/discovery", { scroll: false });
    if (!raw) {
      setError("Campaign setup could not load the selected businesses. Return to Google leads and select them again.");
      return;
    }
    try {
      const pending = JSON.parse(raw) as { lead_ids?: number[]; search_criteria?: { keyword?: string; state?: string; county?: string } };
      const ids = Array.isArray(pending.lead_ids) ? pending.lead_ids.filter((id) => Number.isFinite(Number(id))).map(Number) : [];
      if (!ids.length) throw new Error("No selected businesses were included.");
      setBusy(true);
      void api.validateDiscoveryCampaignSelection(ids).then((selection) => {
        if (selection.rejected.length) {
          setError(selection.rejected.map((item) => `${item.business_name}: ${item.reason}`).join(" "));
          return;
        }
        if (!selection.leads.length) return;
        setCampaignLeads(selection.leads);
        setCampaignLeadIds(selection.leads.map((lead) => Number(lead.id)));
        setCampaignSearchCriteria(pending.search_criteria || selection.search_criteria || null);
        setCampaignStep(true);
      }).catch((e) => {
        setError(e instanceof ApiError ? e.message : String(e));
      }).finally(() => setBusy(false));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [router]);

  const draftsByLead = useMemo(() => new Map(drafts.map((draft) => [Number(draft.lead_id), draft])), [drafts]);
  const selectableLeads = useMemo(() => leads.filter((lead) => lead.draft_eligible && lead.business_lead_type === draftChannel), [leads, draftChannel]);
  const allSelected = selectableLeads.length > 0 && selectableLeads.every((lead) => selected.includes(Number(lead.id)));

  const toggle = (id: number) => setSelected((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);
  const toggleAll = () => setSelected((current) => allSelected
    ? current.filter((id) => !selectableLeads.some((lead) => Number(lead.id) === id))
    : [...new Set([...current, ...selectableLeads.map((lead) => Number(lead.id))])]);

  const generateSelected = async () => {
    setError(""); setMessage("");
    if (!accountId) return setError("Select a connected sender account before generating drafts.");
    if (!selected.length) return setError("Select at least one business with a verified email address.");
    setBusy(true);
    try {
      const job = await api.generateDrafts({
        lead_ids: selected,
        sender_account_id: Number(accountId),
        channel: draftChannel,
      });
      setMessage(`Draft generation job ${job.id} is queued. Drafts remain in Needs Review before sending.`);
      setSelected([]);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally { setBusy(false); }
  };

  const refreshWebsiteOnly = async () => {
    setError(""); setMessage("");
    setClearingWebsiteOnly(true);
    try {
      const result = await api.clearWebsiteOnlyLeads();
      setMessage(`${result.deleted} Website Only record${result.deleted === 1 ? "" : "s"} deleted.`);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally { setClearingWebsiteOnly(false); }
  };

  const label = SECTIONS.find((item) => item.id === section)?.label || SECTIONS[0].label;
  const emailSection = section === "WITH_WEBSITE_EMAIL" || section === "WITHOUT_WEBSITE_EMAIL";

  const startCampaign = async () => {
    if (busy) return;
    setError(""); setMessage("");
    if (!selected.length) return setError("Select at least one email-eligible business.");
    if (selected.length > 100) return setError("Select at most 100 businesses for one campaign.");
    setBusy(true);
    try {
      const selection = await api.validateDiscoveryCampaignSelection(selected);
      if (selection.rejected.length) {
        setError(selection.rejected.map((item) => `${item.business_name}: ${item.reason}`).join(" "));
        return;
      }
      if (!selection.leads.length) {
        setError("No email-eligible businesses were returned. Please refresh the leads and try again.");
        return;
      }
      setCampaignLeads(selection.leads);
      setCampaignLeadIds(selection.leads.map((lead) => Number(lead.id)));
      setCampaignSearchCriteria(selection.search_criteria || null);
      setCampaignStep(true);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  if (campaignStep) {
    return <CampaignSetupView
      leads={campaignLeads}
      initialLeadIds={campaignLeadIds}
      searchCriteria={campaignSearchCriteria}
      onBack={() => { setCampaignStep(false); router.replace("/discovery", { scroll: false }); }}
    />;
  }

  return <>
    <PageHeader title="Business discovery & outreach" description="Browse every scraped business by whether it has a valid website, then prepare eligible email drafts for review." />
    {error && <Alert tone="error" title="Action unavailable">{error}</Alert>}
    {message && <Alert tone="info">{message}</Alert>}
    <div className="my-5 grid gap-3 sm:grid-cols-2">
      {SECTIONS.map((item) => <button key={item.id} type="button" onClick={() => { setSection(item.id); setDraftChannel(item.id === "WITH_WEBSITE_EMAIL" || item.id === "WEBSITE_ONLY" ? "WEBSITE" : "EMAIL"); setSelected([]); setMessage(""); }} className={`rounded-xl border p-4 text-left ${section === item.id ? "border-brand-600 bg-brand-50" : "border-slate-200 bg-white"}`}>
        <span className="block font-semibold text-slate-900">{item.label}</span>
        <span className="mt-1 block text-xs text-slate-500">{counts[item.id] ?? 0} businesses · {item.desc}</span>
      </button>)}
    </div>
    {section === "WEBSITE_ONLY" ? <Card title={label} description="Click a website to open it. Refresh permanently deletes all records in this section.">
      <div className="mb-3 flex justify-end">
        <Button variant="secondary" onClick={() => void refreshWebsiteOnly()} loading={clearingWebsiteOnly}>Refresh</Button>
      </div>
      <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
        {leads.map((lead) => {
          const website = String(lead.website || "").trim();
          return <div key={lead.id} className="flex min-w-0 flex-col gap-1 px-3 py-2 sm:flex-row sm:items-center sm:justify-between">
            <span className="truncate text-sm font-medium text-slate-800">{lead.business_name || "Business"}</span>
            {website && <a className="truncate text-xs text-brand-700 underline hover:text-brand-900" href={websiteHref(website)} target="_blank" rel="noreferrer">{website}</a>}
          </div>;
        })}
        {!leads.length && <p className="p-4 text-center text-sm text-slate-500">No Website Only businesses.</p>}
      </div>
    </Card> : <Card title={label} description="Every matching saved business stays visible regardless of qualification, contact, campaign, or CRM history.">
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Field label="Search businesses" htmlFor="discovery-query"><input id="discovery-query" className={inputCls} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Name, details, email, phone, or location" /></Field>
        <Button variant="secondary" onClick={() => void load()} disabled={busy}>Refresh</Button>
      </div>
      {busy && <div className="mb-4"><Alert tone="info" title="Validating campaign selection">Please wait while the selected businesses are checked.</Alert></div>}
      {emailSection && <div className="mb-4 flex flex-wrap items-end gap-3 rounded-lg bg-slate-50 p-3">
        <Field label="Draft type" htmlFor="discovery-draft-type"><select id="discovery-draft-type" className={inputCls} value={draftChannel} onChange={(event) => setDraftChannel(event.target.value as "WEBSITE" | "EMAIL")}><option value="WEBSITE">Website outreach</option><option value="EMAIL">Email outreach</option></select></Field>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={allSelected} onChange={toggleAll} /> Select all eligible businesses</label>
        <span className="text-sm text-slate-600">{selected.length} selected · {selectableLeads.length} eligible for {draftChannel === "WEBSITE" ? "website" : "email"} outreach</span>
        <Field label="Sending account (required)" htmlFor="discovery-account"><select id="discovery-account" className={inputCls} value={accountId} onChange={(event) => setAccountId(event.target.value)}><option value="">Choose account</option>{accounts.map((account: any) => <option key={account.id} value={account.id}>{account.label} — {account.from_name} &lt;{account.from_email}&gt;</option>)}</select></Field>
        <Button variant="secondary" onClick={() => void generateSelected()} loading={busy} disabled={busy || !selected.length || !accountId}>Write emails for review</Button>
        <Button onClick={() => void startCampaign()} loading={busy} disabled={!selected.length || busy}>Create campaign &amp; write emails</Button>
      </div>}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[1320px] text-left text-sm">
          <thead><tr className="border-b text-xs uppercase text-slate-500">
            <th className="p-2"><input type="checkbox" checked={allSelected} onChange={toggleAll} aria-label="Select all eligible businesses" /></th>
            <th className="p-2">Business & details</th><th className="p-2">Email</th><th className="p-2">Phone</th>
            <th className="p-2">Location</th><th className="p-2">Website</th><th className="p-2">Source & outreach status</th><th className="p-2">Draft</th>
          </tr></thead>
          <tbody>{leads.map((lead) => {
            const draft = draftsByLead.get(Number(lead.id));
            const website = String(lead.website || "").trim();
            const location = [lead.address, lead.city, lead.county, lead.state, lead.country, lead.zip_code].filter(Boolean).join(", ");
            const rawSources: unknown = lead.sources;
            const sources = Array.isArray(rawSources)
              ? rawSources.filter((source: unknown): source is string => typeof source === "string" && Boolean(source.trim()))
              : typeof rawSources === "string" && rawSources.trim()
                ? [rawSources.trim()]
                : typeof lead.source === "string" && lead.source.trim()
                  ? [lead.source.trim()]
                  : [];
            return <tr key={lead.id} className="border-b align-top hover:bg-slate-50">
              <td className="p-2">{lead.draft_eligible && lead.business_lead_type === draftChannel && <input type="checkbox" checked={selected.includes(Number(lead.id))} onChange={() => toggle(Number(lead.id))} aria-label={`Select ${lead.business_name}`} />}</td>
              <td className="p-2">
                <div className="font-medium text-slate-900">{lead.business_name || "Unavailable"}</div>
                {lead.industry && <div className="mt-1 text-xs text-slate-600">{lead.industry}</div>}
                {lead.description && <div className="mt-1 max-w-sm whitespace-normal text-xs text-slate-500">{lead.description}</div>}
                {(lead.contact_name || lead.job_title || lead.linkedin_url) && <div className="mt-1 text-xs text-slate-500">{[lead.contact_name, lead.job_title, lead.linkedin_url].filter(Boolean).join(" · ")}</div>}
              </td>
              <td className="p-2">{lead.email || "—"}{lead.email_status && <div className="mt-1 text-xs text-slate-500">{lead.email_status}</div>}</td>
              <td className="p-2">{lead.phone || "—"}</td>
              <td className="p-2 whitespace-normal">{location || "Unavailable"}</td>
              <td className="p-2">
                {lead.has_website && website
                  ? <><a className="break-all text-brand-700 underline hover:text-brand-900" href={websiteHref(website)} target="_blank" rel="noreferrer">{website}</a>{lead.website_status && <div className="mt-1 text-xs text-slate-500">{lead.website_status}</div>}</>
                  : <><span className="font-medium text-slate-600">No website</span>{website && <div className="mt-1 break-all text-xs text-amber-700">Invalid saved URL: {website}</div>}</>}
              </td>
              <td className="p-2">{sources.length ? sources.join(", ") : "—"}<div className="mt-1 text-xs text-slate-500">{SECTIONS.find((item) => item.id === lead.website_email_section)?.label || "Unclassified"}</div></td>
              <td className="p-2">{draft ? <Link className="text-brand-700 underline" href={`/drafts/${draft.id}`}>{draft.status}</Link> : "—"}</td>
            </tr>;
          })}</tbody>
        </table>
        {!leads.length && <p className="p-8 text-center text-slate-500">No matching businesses in this section.</p>}
      </div>
    </Card>}
  </>;
}
