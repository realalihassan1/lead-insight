"use client";

import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { DataTable } from "@/components/DataTable";
import type { Column } from "@/components/DataTable";
import { ExportControls } from "@/components/ExportControls";
import { LeadDrawer } from "@/components/leads";
import { DraftWorkspace, useEmailRefs } from "@/components/workspace";
import { Alert, Button, Card, Field, inputCls, PageHeader, ProgressBar, Stepper } from "@/components/ui";
import { useAppState, useJob } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { DiscoveryResult, DiscoverySummary, Draft, Job, Lead, ProviderReport, QualifyResult } from "@/lib/types";

const BusinessDiscoveryMap = dynamic(() => import("@/components/business-discovery-map"), {
  loading: () => <div className="lead-map-empty" role="status">Loading map…</div>,
});

const WORKFLOW_STEPS = ["Find Businesses", "Select Leads", "Review Emails"];
const SOURCE_ORDER = ["Foursquare", "OpenStreetMap", "Overture Maps"];
const LEAD_SECTIONS = [
  ["WITH_WEBSITE_EMAIL", "Businesses With Websites"],
  ["WITHOUT_WEBSITE_EMAIL", "Businesses Without Websites"],
  ["WEBSITE_ONLY", "Website Only"],
  ["DISCARDED_NO_WEBSITE_EMAIL", "Discarded"],
] as const;
const PENDING_CAMPAIGN_KEY = "onexa.pending-discovery-campaign";

const PROVIDER_STATUS: Record<string, { label: string; cls: string }> = {
  success: { label: "Completed", cls: "bg-emerald-50 text-emerald-700 ring-emerald-600/20" },
  skipped: { label: "Skipped", cls: "bg-slate-50 text-slate-600 ring-slate-500/20" },
  partial: { label: "Partial", cls: "bg-amber-50 text-amber-700 ring-amber-600/20" },
  failed: { label: "Failed", cls: "bg-rose-50 text-rose-700 ring-rose-600/20" },
  not_configured: { label: "Not configured", cls: "bg-slate-50 text-slate-600 ring-slate-500/20" },
  running: { label: "Searching…", cls: "bg-sky-50 text-sky-700 ring-sky-600/20" },
};

function Pill({ children, cls }: { children: React.ReactNode; cls: string }) {
  return (
    <span className={`inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${cls}`}>
      {children}
    </span>
  );
}

function location(l: Lead) {
  const parts = [l.city, l.state].filter(Boolean);
  const text = parts.join(", ");
  if (text && l.zip_code) return `${text} ${l.zip_code}`;
  return text || l.zip_code || l.address || "—";
}

function shortDate(value?: string) {
  if (!value) return "";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value.slice(0, 10) : d.toLocaleDateString();
}

/** Informational discovery history; qualification statuses are intentionally omitted. */
function HistoryBadges({ l }: { l: Lead }) {
  const badges: React.ReactNode[] = [];
  if (l.previously_contacted) {
    badges.push(<Pill key="c" cls="bg-violet-50 text-violet-700 ring-violet-600/20">Previously contacted{l.last_contacted_at ? ` · ${shortDate(l.last_contacted_at)}` : ""}</Pill>);
  }
  if (l.campaigns && l.campaigns.length) {
    badges.push(<Pill key="m" cls="bg-sky-50 text-sky-700 ring-sky-600/20">In campaign</Pill>);
  }
  if (l.previously_discovered) {
    badges.push(<Pill key="p" cls="bg-slate-50 text-slate-600 ring-slate-500/20">Previously found</Pill>);
  }
  return badges.length ? <div className="flex flex-wrap gap-1">{badges}</div> : <span className="text-slate-400">No prior activity</span>;
}

const dash = <span className="text-slate-400">—</span>;

const columns: Column<Lead>[] = [
  {
    key: "business_name",
    header: "Business",
    render: (l) => (
      <div className="min-w-0">
        <span className="font-medium text-slate-900">{l.business_name || "—"}</span>
        {l.industry && <div className="text-xs text-slate-500">{l.industry}</div>}
      </div>
    ),
  },
  {
    key: "address",
    header: "Address",
    render: (l) => <span className="text-slate-700">{l.address || location(l)}</span>,
    value: (l) => l.address || location(l),
  },
  {
    key: "phone",
    header: "Phone",
    render: (l) => (l.phone ? <span className="whitespace-nowrap">{l.phone}</span> : dash),
  },
  {
    key: "website",
    header: "Website",
    render: (l) =>
      l.website ? (
        <a
          href={/^https?:\/\//i.test(l.website) ? l.website : `https://${l.website}`}
          target="_blank"
          rel="noreferrer"
          className="break-all text-brand-700 hover:underline"
          onClick={(e) => e.stopPropagation()}
        >
          {l.website.replace(/^https?:\/\//i, "").replace(/\/$/, "")}
        </a>
      ) : dash,
  },
  {
    key: "email",
    header: "Email",
    render: (l) => (l.email ? <span className="break-all">{l.email}</span> : dash),
  },
  {
    key: "sources",
    header: "Sources",
    render: (l) => (
      <div className="flex flex-wrap gap-1">
        {(l.sources && l.sources.length ? l.sources : [l.source]).filter(Boolean).map((s) => (
          <Pill key={s} cls="bg-white text-slate-700 ring-slate-300">{s}</Pill>
        ))}
      </div>
    ),
    value: (l) => (l.sources || [l.source]).join(", "),
  },
  {
    key: "website_email_section",
    header: "Business Section",
    render: (l) => <Pill cls="bg-sky-50 text-sky-700 ring-sky-600/20">{LEAD_SECTIONS.find(([key]) => key === l.website_email_section)?.[1] || "Discarded"}</Pill>,
    value: (l) => LEAD_SECTIONS.find(([key]) => key === l.website_email_section)?.[1] || "Discarded",
  },
  {
    key: "history",
    header: "History",
    render: (l) => <HistoryBadges l={l} />,
    value: (l) => (l.previously_contacted ? "contacted" : l.previously_discovered ? "previously found" : "new"),
  },
];

function ProviderCard({ name, report, pendingCount }: { name: string; report?: ProviderReport; pendingCount?: number }) {
  const status = report?.status || (pendingCount !== undefined ? "running" : "not_configured");
  const meta = PROVIDER_STATUS[status] || PROVIDER_STATUS.failed;
  return (
    <div className="rounded-lg border border-slate-200 p-3" data-testid={`provider-${name}`}>
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm font-semibold text-slate-900">{name}</p>
        <Pill cls={meta.cls}>{meta.label}</Pill>
      </div>
      {report ? (
        status === "not_configured" || status === "skipped" ? (
          <p className="mt-2 text-xs text-slate-500">{report.note || "Not configured."}</p>
        ) : (
          <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-xs text-slate-600">
            <dt>Records retrieved</dt><dd className="text-right tabular-nums">{report.returned}</dd>
            <dt>In final results</dt><dd className="text-right tabular-nums">{report.in_results}</dd>
            <dt>Found only here</dt><dd className="text-right tabular-nums">{report.unique_contributed}</dd>
            <dt>Areas searched</dt><dd className="text-right tabular-nums">{report.regions_searched}{report.regions_not_searched ? ` (+${report.regions_not_searched} skipped)` : ""}</dd>
            <dt>Time</dt><dd className="text-right tabular-nums">{report.seconds}s</dd>
          </dl>
        )
      ) : (
        <p className="mt-2 text-xs text-slate-500">{pendingCount ? `${pendingCount} found so far` : "Searching…"}</p>
      )}
      {report && report.errors.length > 0 && (
        <p className="mt-2 text-xs text-amber-700">{report.errors.slice(0, 2).join(" · ")}</p>
      )}
    </div>
  );
}

function DiscoveryReport({ summary }: { summary: DiscoverySummary }) {
  const names = SOURCE_ORDER.filter((n) => summary.providers[n]).concat(Object.keys(summary.providers).filter((n) => !SOURCE_ORDER.includes(n)));
  const area = summary.area;
  return (
    <Card title="Sources" description="What each source returned for this search.">
      <div className="grid gap-3 sm:grid-cols-3">
        {names.map((n) => <ProviderCard key={n} name={n} report={summary.providers[n]} />)}
      </div>
      <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm text-slate-700" data-testid="discovery-totals">
        <span><strong>{summary.displayed}</strong> unique businesses</span>
        <span>{summary.raw_total} records from all sources</span>
        <span>{summary.duplicates} duplicates merged</span>
        {summary.previously_discovered > 0 && <span>{summary.previously_discovered} found in earlier searches (included)</span>}
        {summary.outside_boundary > 0 && <span>{summary.outside_boundary} outside the selected area left out</span>}
        {summary.max_results && <span>Limited to {summary.max_results}</span>}
      </div>
      {area && (
        <p className="mt-2 text-xs text-slate-500">
          Area: {area.matched_name || area.label} ·{" "}
          {area.precision === "polygon" ? "exact boundary" : area.precision === "approximate" ? "approximate area" : area.precision === "bbox" ? "rectangular area" : "text location only"}
          {area.note ? ` · ${area.note}` : ""}
        </p>
      )}
      {summary.partial && (
        <div className="mt-3"><Alert tone="warning">Some sources returned partial results or failed; the results from the others are shown.</Alert></div>
      )}
    </Card>
  );
}

export default function LeadGenView() {
  const router = useRouter();
  const { criteria, setCriteria, refreshStats, bumpData, jobIds, setJobId } = useAppState();
  const emailRefs = useEmailRefs();
  const [regions, setRegions] = useState<Array<{ name: string; code?: string }>>([]);
  const [regionsLoading, setRegionsLoading] = useState(false);
  const [regionsError, setRegionsError] = useState<string | null>(null);
  const [regionsRetry, setRegionsRetry] = useState(0);
  const [counties, setCounties] = useState<string[]>([]);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [campaignError, setCampaignError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [startingCampaign, setStartingCampaign] = useState(false);
  const [detail, setDetail] = useState<Lead | null>(null);
  const [selectedOutreach, setSelectedOutreach] = useState<number[]>([]);
  const [resultSection, setResultSection] = useState("ALL");
  const [filtersOpen, setFiltersOpen] = useState(true);
  const [pastLeadsOpen, setPastLeadsOpen] = useState(false);
  const [writingLeadId, setWritingLeadId] = useState<number | null>(null);
  const [emailDraftId, setEmailDraftId] = useState<number | null>(null);
  const [emailDraftError, setEmailDraftError] = useState<string | null>(null);
  const [selectedWriteIds, setSelectedWriteIds] = useState<number[]>([]);
  const [writingSelected, setWritingSelected] = useState(false);
  const [emailDraftQueue, setEmailDraftQueue] = useState<number[]>([]);

  useEffect(() => {
    let active = true;
    setCriteria({ state: "", county: "", province: "", emirate: "", administrative_region: "", district: "" });
    setRegions([]);
    setRegionsError(null);
    setRegionsLoading(true);
    api.regions(criteria.country)
      .then((response) => {
        if (!active) return;
        setRegions(response.regions || []);
        if (response.error) setRegionsError(response.error);
      })
      .catch((error) => {
        if (!active) return;
        setRegions([]);
        setRegionsError(error instanceof ApiError ? error.message : String(error));
      })
      .finally(() => { if (active) setRegionsLoading(false); });
    return () => { active = false; };
  }, [criteria.country, regionsRetry, setCriteria]);

  useEffect(() => {
    let active = true;
    if (!criteria.state) {
      setCounties([]);
      setLoadErr(null);
      return () => { active = false; };
    }
    setCounties([]);
    setLoadErr(null);
    api
      .counties(criteria.state)
      .then((r) => { if (active) setCounties(r.counties); })
      .catch((e) => { if (active) setLoadErr(e instanceof ApiError ? e.message : String(e)); });
    return () => { active = false; };
  }, [criteria.state]);

  const { job, error: pollError, running } = useJob<DiscoveryResult>(
    jobIds.discover,
    (j: Job<DiscoveryResult>) => {
      if (j.status === "succeeded") {
        refreshStats();
        bumpData();
      }
    },
    () => setJobId("discover", undefined),
  );

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setWarning(null);
    setStartError(null);

    if (!criteria.keyword.trim()) return setWarning("Please enter a business type or keyword.");
    if (regionsLoading) return setWarning("Wait for State / Province options to finish loading.");
    if (regionsError) return setWarning("State / Province options could not be loaded. Use Retry beside the dropdown and try again.");
    if (!criteria.state) return setWarning(criteria.country === "Pakistan" ? "Please select a Province / Administrative Region." : criteria.country === "Canada" || criteria.country === "United Arab Emirates" ? "Please select a Province." : "Please select a U.S. State.");
    if (!["Canada", "United Arab Emirates", "Pakistan"].includes(criteria.country) && !criteria.county) return setWarning("Please select a County.");

    setStarting(true);
    setSelectedOutreach([]);
    setResultSection("ALL");
    try {
      const j = await api.discoverBusinesses({
        ...criteria,
        limit: criteria.quantity_enabled ? Number(criteria.limit) || null : null,
        quantity_enabled: Boolean(criteria.quantity_enabled),
      });
      setJobId("discover", j.id);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && err.activeJob) {
        setStartError(`Another operation (${err.activeJob.type}) is already running. Wait for it to finish.`);
        if (err.activeJob.type === "search") setJobId("discover", err.activeJob.id);
      } else {
        setStartError(err instanceof ApiError ? err.message : String(err));
      }
    } finally {
      setStarting(false);
    }
  };

  const result = job?.status === "succeeded" ? job.result : null;
  const summary = result?.provider_summary;
  const partial = running ? job?.partial : null;
  const leads = useMemo(() => result?.leads || partial?.leads || [], [result, partial]);
  const categorizedLeads = useMemo(() => leads.map((lead) => ({
    ...lead,
    website_email_section: lead.website_email_section || (lead.has_website
      ? (lead.has_email ? "WITH_WEBSITE_EMAIL" : "WEBSITE_ONLY")
      : (lead.has_email ? "WITHOUT_WEBSITE_EMAIL" : "DISCARDED_NO_WEBSITE_EMAIL")),
  })), [leads]);
  const categoryCounts = useMemo(() => ({
    WITH_WEBSITE_EMAIL: categorizedLeads.filter((lead) => lead.website_email_section === "WITH_WEBSITE_EMAIL").length,
    WITHOUT_WEBSITE_EMAIL: categorizedLeads.filter((lead) => lead.website_email_section === "WITHOUT_WEBSITE_EMAIL").length,
    WEBSITE_ONLY: categorizedLeads.filter((lead) => lead.website_email_section === "WEBSITE_ONLY").length,
    DISCARDED_NO_WEBSITE_EMAIL: categorizedLeads.filter((lead) => lead.website_email_section === "DISCARDED_NO_WEBSITE_EMAIL").length,
  }), [categorizedLeads]);
  const visibleLeads = useMemo(() => resultSection === "ALL" ? categorizedLeads : categorizedLeads.filter((lead) => lead.website_email_section === resultSection), [categorizedLeads, resultSection]);
  const directEmailLeads = useMemo(() => categorizedLeads.filter((lead) => {
    const email = String(lead.email || "").trim();
    return lead.id != null && /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)
      && !["example.com", "example.org", "example.net", "domain.com", "email.com"].includes(email.split("@").pop()?.toLowerCase() || "");
  }), [categorizedLeads]);
  const emailEligible = useMemo(() => categorizedLeads.filter((lead) => {
    const email = String(lead.email || "").trim();
    const status = String(lead.email_status || "").toUpperCase();
    return ["WITH_WEBSITE_EMAIL", "WITHOUT_WEBSITE_EMAIL"].includes(String(lead.website_email_section))
      && lead.id != null
      && /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)
      && !["example.com", "example.org", "example.net", "domain.com", "email.com"].includes(email.split("@").pop()?.toLowerCase() || "")
      && ["VALID", "VERIFIED"].includes(status);
  }), [categorizedLeads]);
  const selectedEmailLeads = emailEligible.filter((lead) => lead.id != null && selectedOutreach.includes(Number(lead.id)));
  const busy = starting || running;
  const stage = job?.progress?.message || "";
  const failed = job?.status === "failed";

  const startDiscoveryCampaign = async () => {
    if (startingCampaign) return;
    setCampaignError(null);
    const ids = selectedOutreach.filter(Number.isFinite);
    if (!ids.length) return setCampaignError("Select at least one Website Lead or Email Lead.");
    setStartingCampaign(true);
    try {
      const selection = await api.validateDiscoveryCampaignSelection(ids);
      if (selection.rejected.length) {
        setCampaignError(selection.rejected.map((item) => `${item.business_name}: ${item.reason}`).join(" "));
        return;
      }
      if (!selection.leads.length) {
        setCampaignError("No email-eligible businesses were returned by the server. Refresh the leads and try again.");
        return;
      }
      const campaignCriteria = selection.search_criteria || {
        keyword: criteria.keyword, state: criteria.state, county: criteria.county,
      };
      sessionStorage.setItem(PENDING_CAMPAIGN_KEY, JSON.stringify({
        lead_ids: selection.leads.map((lead) => Number(lead.id)),
        search_criteria: campaignCriteria,
      }));
      router.push("/discovery?campaignSetup=1");
    } catch (error) {
      setCampaignError(error instanceof ApiError ? error.message : String(error));
    } finally {
      setStartingCampaign(false);
    }
  };

  const writeBusinessEmail = async (lead: Lead) => {
    const email = String(lead.email || "").trim();
    if (!email || writingLeadId !== null) return;
    setWritingLeadId(Number(lead.id));
    setEmailDraftError(null);
    setEmailDraftQueue([]);
    try {
      const facts = [
        lead.industry ? `Business category: ${lead.industry}` : "",
        [lead.address, lead.city, lead.state, lead.country].filter(Boolean).join(", ")
          ? `Location: ${[lead.address, lead.city, lead.state, lead.country].filter(Boolean).join(", ")}` : "",
        lead.description ? `Business description: ${lead.description}` : "",
        lead.website ? `Website: ${lead.website}` : "",
      ].filter(Boolean).join("\n");
      const result = await api.manualDraft({
        email,
        name: String(lead.contact_name || ""),
        company: String(lead.business_name || ""),
        industry: String(lead.industry || ""),
        notes: facts,
        sender_account_id: emailRefs.defaultAccount,
      });
      setEmailDraftId(result.draft.id);
      bumpData();
    } catch (error) {
      setEmailDraftError(error instanceof ApiError ? error.message : String(error));
    } finally {
      setWritingLeadId(null);
    }
  };

  const writeSelectedEmails = async () => {
    if (writingSelected) return;
    const selected = directEmailLeads.filter((lead) => selectedWriteIds.includes(Number(lead.id)));
    if (!selected.length) return;
    setWritingSelected(true);
    setEmailDraftError(null);
    const draftIds: number[] = [];
    const errors: string[] = [];
    try {
      for (const lead of selected) {
        try {
          const facts = [
            lead.industry ? `Business category: ${lead.industry}` : "",
            [lead.address, lead.city, lead.state, lead.country].filter(Boolean).join(", ")
              ? `Location: ${[lead.address, lead.city, lead.state, lead.country].filter(Boolean).join(", ")}` : "",
            lead.description ? `Business description: ${lead.description}` : "",
            lead.website ? `Website: ${lead.website}` : "",
          ].filter(Boolean).join("\n");
          const result = await api.manualDraft({
            email: String(lead.email || "").trim(),
            name: String(lead.contact_name || ""),
            company: String(lead.business_name || ""),
            industry: String(lead.industry || ""),
            notes: facts,
            sender_account_id: emailRefs.defaultAccount,
          });
          draftIds.push(result.draft.id);
        } catch (error) {
          errors.push(`${lead.business_name || lead.email}: ${error instanceof ApiError ? error.message : String(error)}`);
        }
      }
      setSelectedWriteIds([]);
      if (draftIds.length) {
        setEmailDraftQueue(draftIds.slice(1));
        setEmailDraftId(draftIds[0]);
        bumpData();
      }
      if (errors.length) setEmailDraftError(`${draftIds.length} email draft${draftIds.length === 1 ? "" : "s"} ready. ${errors.join(" ")}`);
      else if (!draftIds.length) setEmailDraftError("No email drafts could be created. Check that the addresses are valid.");
    } finally {
      setWritingSelected(false);
    }
  };

  return (
    <>
      <PageHeader
        title="Google leads"
        description="Find businesses across configured sources and view each one in its ONEXA category."
      />
      <Stepper steps={WORKFLOW_STEPS} current={1} className="mb-4" />

      <div className="mt-4 flex flex-col gap-3">
        <div className="lead-discovery-stage" data-testid="lead-discovery-stage">
          <section className={`lead-floating-panel lead-filter-panel ${filtersOpen ? "is-open" : "is-collapsed"} ${pastLeadsOpen ? "has-past-leads" : ""}`} aria-label="Search filters and recent qualified leads">
            <div className="lead-panel-heading">
              <div>
                <p className="lead-panel-eyebrow">BUSINESS DISCOVERY</p>
                <h2 className="lead-panel-title">Find businesses</h2>
              </div>
              <button type="button" className="lead-panel-toggle" onClick={() => setFiltersOpen((open) => !open)} aria-expanded={filtersOpen} aria-controls="lead-search-form">
                {filtersOpen ? "Collapse" : "Filters"}
              </button>
            </div>
            <div className="lead-search-layout">
              <div id="lead-search-form" className="lead-filter-content" hidden={!filtersOpen}>
                {loadErr && <div className="lead-form-alert"><Alert tone="error">{loadErr}</Alert></div>}
                <form className="lead-filter-form" onSubmit={submit} noValidate>
                  <Field label="Business type" htmlFor="keyword">
                    <input
                      id="keyword"
                      className={inputCls}
                      placeholder="e.g. KFC, roofer, dentist"
                      value={criteria.keyword}
                      onChange={(e) => setCriteria({ keyword: e.target.value })}
                      autoComplete="off"
                      disabled={busy}
                    />
                  </Field>

                  <Field label="Country" htmlFor="country">
                    <select
                      id="country"
                      className={inputCls}
                      value={criteria.country}
                      onChange={(e) => setCriteria({ country: e.target.value, state: "", province: "", emirate: "", administrative_region: "", district: "", county: "", city: "" })}
                      disabled={busy}
                    >
                      <option value="United States">United States</option>
                      <option value="Canada">Canada</option>
                      <option value="United Arab Emirates">United Arab Emirates (AE)</option>
                      <option value="Pakistan">Pakistan (PK)</option>
                    </select>
                  </Field>

                  <Field label={criteria.country === "Pakistan" ? "Province / Administrative Region" : criteria.country === "Canada" || criteria.country === "United Arab Emirates" ? "Province" : "State"} htmlFor={criteria.country === "Canada" ? "province" : criteria.country === "United Arab Emirates" ? "emirate" : criteria.country === "Pakistan" ? "administrative-region" : "state"}>
                    <select
                      id={criteria.country === "Canada" ? "province" : criteria.country === "United Arab Emirates" ? "emirate" : criteria.country === "Pakistan" ? "administrative-region" : "state"}
                      className={inputCls}
                      value={criteria.state}
                      onChange={(e) => setCriteria({ state: e.target.value, province: criteria.country === "Canada" ? e.target.value : "", emirate: criteria.country === "United Arab Emirates" ? e.target.value : "", administrative_region: criteria.country === "Pakistan" ? e.target.value : "", county: "" })}
                      disabled={busy || regionsLoading || !!regionsError || regions.length === 0}
                    >
                      <option value="">{regionsLoading ? "Loading regions…" : regionsError ? "Regions unavailable" : regions.length ? criteria.country === "Pakistan" ? "Select a Province / Administrative Region" : criteria.country === "Canada" || criteria.country === "United Arab Emirates" ? "Select a Province" : "Select a State" : "No regions available"}</option>
                      {regions.map((entry) => <option key={`${entry.name}-${entry.code || ""}`} value={entry.name}>{entry.code ? `${entry.name} (${entry.code})` : entry.name}</option>)}
                    </select>
                    {regionsError && <p className="mt-1 text-xs text-rose-700">Could not load regions: {regionsError} <button type="button" className="underline" onClick={() => setRegionsRetry((n) => n + 1)}>Retry</button></p>}
                    {!regionsLoading && !regionsError && regions.length === 0 && <p className="mt-1 text-xs text-slate-500">No regions are available for this country.</p>}
                  </Field>

                  {!(["Canada", "United Arab Emirates", "Pakistan"].includes(criteria.country)) && <Field label="County" htmlFor="county">
                    <select
                      id="county"
                      className={inputCls}
                      value={criteria.county}
                      disabled={busy || !criteria.state}
                      onChange={(e) => setCriteria({ county: e.target.value })}
                    >
                      <option value="">{criteria.state ? "Select a County" : "Select a State First"}</option>
                      {counties.map((c) => <option key={c} value={c}>{c}</option>)}
                    </select>
                  </Field>}

                  <div className="lead-location-fields">
                    {criteria.country === "Pakistan" && <Field label="City (optional)" htmlFor="city">
                      <input
                        id="city"
                        className={inputCls}
                        placeholder="e.g. Savannah"
                        value={criteria.city}
                        onChange={(e) => setCriteria({ city: e.target.value })}
                        disabled={busy}
                      />
                    </Field>}
                    {criteria.country === "Pakistan" && <Field label="District / Area (optional)" htmlFor="district">
                      <input
                        id="district"
                        className={inputCls}
                        value={criteria.district || ""}
                        onChange={(e) => setCriteria({ district: e.target.value })}
                        disabled={busy}
                      />
                    </Field>}
                    <Field label={criteria.country === "Canada" || criteria.country === "Pakistan" ? "Postal code (optional)" : "ZIP (optional)"} htmlFor="zip">
                      <input
                        id="zip"
                        className={inputCls}
                        placeholder={criteria.country === "Pakistan" ? "e.g. 54000" : criteria.country === "Canada" ? "e.g. M5V 2T6" : ""}
                        value={criteria.zip_code}
                        onChange={(e) => setCriteria({ zip_code: e.target.value })}
                        disabled={busy}
                      />
                    </Field>
                  </div>

                  <div className="lead-max-results">
                    <Field label="Discovery quantity" htmlFor="quantity-mode">
                      <select id="quantity-mode" className={inputCls} value={criteria.quantity_enabled ? "specific" : "maximum"} onChange={(e) => setCriteria({ quantity_enabled: e.target.value === "specific" })} disabled={busy}>
                        <option value="specific">Specific number of businesses</option>
                        <option value="maximum">Maximum available within source limits</option>
                      </select>
                    </Field>
                    {criteria.quantity_enabled && (
                      <Field label="Target businesses" htmlFor="limit" hint="Only businesses inside the selected area count. Other sources stop once the target is reached.">
                        <input
                          id="limit"
                          type="number"
                          min={1}
                          max={5000}
                          className={inputCls}
                          value={criteria.limit}
                          onChange={(e) => setCriteria({ limit: Math.max(1, Math.min(5000, Number(e.target.value) || 1)) })}
                          disabled={busy}
                        />
                      </Field>
                    )}
                  </div>

                  {warning && <div className="lead-form-alert"><Alert tone="warning">{warning}</Alert></div>}
                  {startError && <div className="lead-form-alert"><Alert tone="error">{startError}</Alert></div>}
                  {campaignError && <div className="lead-form-alert"><Alert tone="error" title="Campaign setup unavailable">{campaignError}</Alert></div>}

                  <Button type="submit" className="w-full" loading={busy} data-testid="find-businesses-button">
                    {busy
                      ? (criteria.quantity_enabled ? "Searching Foursquare first…" : "Searching all sources…")
                      : "Find Businesses"}
                  </Button>
                  <p className="text-xs text-slate-500">{criteria.quantity_enabled
                    ? "Foursquare is searched first. OpenStreetMap and Overture Maps are only used if more businesses are needed."
                    : "Searches Foursquare, OpenStreetMap and Overture Maps together."}</p>
                </form>
              </div>
              <div className="lead-results-panel">
                <div className="lead-panel-heading lead-results-heading">
                  <div>
                    <p className="lead-panel-eyebrow">DISCOVERY HISTORY</p>
                    <h2 className="lead-panel-title">Recent businesses</h2>
                  </div>
                  <button type="button" className="lead-panel-toggle" onClick={() => setPastLeadsOpen((open) => !open)} aria-expanded={pastLeadsOpen} aria-controls="lead-result-content">
                    {pastLeadsOpen ? "Hide history" : "View recent businesses"}
                  </button>
                </div>
                <div id="lead-result-content" className="lead-result-content" hidden={!pastLeadsOpen}>
                  <div className="lead-past-leads-body"><p className="p-4 text-sm text-slate-500">Open the Business Discovery workspace to browse all saved businesses by ONEXA category.</p></div>
                </div>
              </div>
            </div>
          </section>

          <div className="lead-map-status" aria-live="polite">
            {busy && <>
              <div className="flex items-center justify-between gap-3">
                <p className="text-sm font-semibold" data-testid="stage-message">{stage || "Starting…"}</p>
                <span className="text-xs tabular-nums text-slate-300">{partial ? `${partial.unique_count} found so far` : ""}</span>
              </div>
              <div className="mt-2"><ProgressBar current={job?.progress?.current || 0} total={job?.progress?.total || 0} /></div>
              {partial && partial.pending.length > 0 && (
                <p className="mt-2 text-xs text-slate-300">Still searching: {partial.pending.join(", ")}. Results update as they arrive.</p>
              )}
            </>}
            {failed && <Alert tone="error" title="The search failed">{job?.error || "Unknown error."}</Alert>}
            {pollError && <Alert tone="error">{pollError}</Alert>}
            {summary && <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" data-testid="run-summary">
              <div><small>Businesses</small><strong>{summary.displayed}</strong></div>
              <div><small>Duplicates merged</small><strong>{summary.duplicates}</strong></div>
              <div><small>Found before</small><strong>{summary.previously_discovered}</strong></div>
              <div><small>Sources</small><strong>{Object.values(summary.providers).filter((p) => p.status === "success" || p.status === "partial").length}/{Object.keys(summary.providers).length}</strong></div>
            </div>}
          </div>
          <div className="lead-map-layer">
            {(busy || result) ? (
              <BusinessDiscoveryMap
                leads={leads}
                keyword={criteria.keyword}
                location={[criteria.city, criteria.county, criteria.state, criteria.country].filter(Boolean).join(", ")}
                busy={busy}
                onSelectLead={setDetail}
              />
            ) : <div className="lead-map-empty">Run a search to explore businesses on the map.</div>}
          </div>
        </div>

        <div className="min-w-0 space-y-4">
          {summary && <DiscoveryReport summary={summary} />}

          {!!leads.length && <Card title="Lead sections" description="Businesses are grouped by valid website and email availability.">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              {LEAD_SECTIONS.map(([key, title]) => <button type="button" key={key} onClick={() => setResultSection(key)} className={`rounded-lg border p-3 text-left ${resultSection === key ? "border-brand-600 bg-brand-50" : "border-slate-200"}`}><span className="text-sm font-medium">{title}</span><strong className="mt-1 block text-2xl">{categoryCounts[key]}</strong></button>)}
            </div>
            <button type="button" className="mt-3 text-xs text-brand-700 underline" onClick={() => setResultSection("ALL")}>Show all {categorizedLeads.length} businesses</button>
          </Card>}

          {busy && partial && (
            <Card title="Sources">
              <div className="grid gap-3 sm:grid-cols-3">
                {SOURCE_ORDER.filter((n) => partial.counts && n in partial.counts).map((n) => (
                  <div key={n} className="rounded-lg border border-slate-200 p-3">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-sm font-semibold text-slate-900">{n}</p>
                      <Pill cls={(PROVIDER_STATUS[partial.statuses?.[n] || (partial.pending.includes(n) ? "running" : "success")] || PROVIDER_STATUS.failed).cls}>
                        {(PROVIDER_STATUS[partial.statuses?.[n] || (partial.pending.includes(n) ? "running" : "success")] || PROVIDER_STATUS.failed).label}
                      </Pill>
                    </div>
                    <p className="mt-2 text-xs text-slate-500">{partial.counts[n]} records so far</p>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {(result || (busy && leads.length > 0)) && (
            <Card
              title={result ? `Businesses (${visibleLeads.length})` : `Businesses so far (${visibleLeads.length})`}
              description="Businesses are grouped by website and email availability. Website URLs open in a new tab."
              actions={result ? (
                <ExportControls
                  defaultScope="all"
                  selectedIds={leads.map((l) => Number(l.id)).filter((n) => Number.isFinite(n))}
                  compact
                />
              ) : undefined}
            >
              <DataTable
                testId="discovery-results"
                columns={[
                  ...columns,
                  {
                    key: "email_action",
                    header: "Email",
                    render: (lead) => lead.email
                      ? <Button type="button" variant="secondary" className="whitespace-nowrap px-3 py-1.5 text-xs" loading={writingLeadId === Number(lead.id)} disabled={writingLeadId !== null || !lead.id} onClick={(event) => { event.stopPropagation(); void writeBusinessEmail(lead); }}>Write email</Button>
                      : <span className="text-xs text-slate-400">No email found</span>,
                  },
                ]}
                rows={visibleLeads}
                rowKey={(l, i) => `${l.id ?? (l.provider_ids || []).join("|") ?? l.business_name}-${i}`}
                onRowClick={setDetail}
                searchable
                searchPlaceholder="Search results…"
                emptyMessage="No businesses matched this search in any source. Try a broader keyword or a larger area."
              />
              {emailDraftError && <div className="mt-3"><Alert tone="error" title="Could not write this email">{emailDraftError}</Alert></div>}
              <p className="mt-3 text-xs text-slate-500">Use <strong>Write email</strong> on a business to create one email directly. It opens in review before sending. Bulk campaign setup below requires verified email addresses.</p>
            </Card>
          )}

          {result && (
            <Card>
              <div className="flex flex-wrap items-center justify-between gap-4" data-testid="outreach-card">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-semibold text-brand-900">Create a campaign from these businesses</p>
                  <p className="mt-0.5 text-sm text-slate-600">
                    {emailEligible.length} of {categorizedLeads.length} businesses have verified, usable email addresses. Select recipients, write personalized emails, then review each one before sending.
                  </p>
                  {campaignError && <div className="mt-3"><Alert tone="error" title="Could not start campaign">{campaignError}</Alert></div>}
                  <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={emailEligible.length > 0 && emailEligible.every((lead) => selectedOutreach.includes(Number(lead.id)))} onChange={(event) => { setCampaignError(null); setSelectedOutreach(event.target.checked ? emailEligible.map((lead) => Number(lead.id)) : []); }} />Select all email-eligible businesses</label>
                  {emailEligible.length ? <div className="mt-2 max-h-40 overflow-auto space-y-1">{emailEligible.map((lead) => <label key={lead.id} className="flex items-center gap-2 text-xs"><input type="checkbox" checked={selectedOutreach.includes(Number(lead.id))} onChange={(event) => { setCampaignError(null); setSelectedOutreach((current) => event.target.checked ? [...new Set([...current, Number(lead.id)])] : current.filter((id) => id !== Number(lead.id))); }} />{lead.business_name} · {LEAD_SECTIONS.find(([key]) => key === lead.website_email_section)?.[1]} · {lead.email} · {String(lead.email_status || "").toUpperCase()}</label>)}</div> : <p className="mt-3 text-xs text-slate-500">No verified, usable emails are available for a campaign from this search. Campaigns require a VALID or VERIFIED email; the businesses remain saved and available for review.</p>}
                </div>
                {emailEligible.length > 0 && <Button type="button" onClick={startDiscoveryCampaign} loading={startingCampaign} disabled={busy || startingCampaign || !selectedEmailLeads.length} data-testid="prepare-outreach">
                  {startingCampaign ? "Preparing campaign…" : `Create Campaign (${selectedEmailLeads.length} selected)`}
                </Button>}
              </div>
            </Card>
          )}

          {result && directEmailLeads.length > 0 && (
            <Card title="Write emails now" description="Create individual drafts for businesses with an email address, then review and send each one. Drafting is available even when an address has not been verified; campaign sending still requires verified recipients.">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={selectedWriteIds.length === directEmailLeads.length} onChange={(event) => setSelectedWriteIds(event.target.checked ? directEmailLeads.map((lead) => Number(lead.id)) : [])} />
                  Select all {directEmailLeads.length} businesses with email addresses
                </label>
                <Button type="button" onClick={() => void writeSelectedEmails()} loading={writingSelected} disabled={writingSelected || selectedWriteIds.length === 0} data-testid="write-discovery-emails">
                  {writingSelected ? "Writing emails…" : `Write emails for selected (${selectedWriteIds.length})`}
                </Button>
              </div>
              <div className="mt-3 max-h-48 space-y-1 overflow-auto">
                {directEmailLeads.map((lead) => <label key={lead.id} className="flex items-center gap-2 text-xs">
                  <input type="checkbox" checked={selectedWriteIds.includes(Number(lead.id))} onChange={(event) => setSelectedWriteIds((current) => event.target.checked ? [...new Set([...current, Number(lead.id)])] : current.filter((id) => id !== Number(lead.id)))} />
                  {lead.business_name || "Business"} · {lead.email} · {String(lead.email_status || "unverified").toUpperCase()}
                </label>)}
              </div>
            </Card>
          )}

          {!job && !pollError && (
            <Card>
              <p className="text-sm text-slate-500">
                Enter a business type and location, then press <strong>Find Businesses</strong>. Foursquare,
                OpenStreetMap and Overture Maps are searched together; duplicates are merged and every matching
                business is listed — with or without a website, email or phone.
              </p>
            </Card>
          )}
        </div>
      </div>

      <LeadDrawer lead={detail} onClose={() => setDetail(null)} />
      <DraftWorkspace
        draftId={emailDraftId}
        onClose={() => {
          if (emailDraftQueue.length) {
            setEmailDraftId(emailDraftQueue[0]);
            setEmailDraftQueue((queue) => queue.slice(1));
          } else {
            setEmailDraftId(null);
          }
        }}
        onChanged={() => { bumpData(); }}
        accounts={emailRefs.accounts}
        proposals={emailRefs.proposals}
      />
    </>
  );
}
