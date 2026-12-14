"use client";

import { useEffect } from "react";
import { createPortal } from "react-dom";
import type { Column } from "./DataTable";
import { Badge, ScoreBar } from "./ui";
import type { Lead } from "@/lib/types";
import { LEAD_FIELDS } from "@/lib/types";
import { display, formatDate, parseAiAnalysis, sendEligibility, titleCase, websiteHref } from "@/lib/format";

const RECIPIENT_LABELS: Record<string, string> = {
  owner: "Owner / Decision-Maker",
  technical: "Project / Technical",
  general: "General Company Email",
  sales: "Sales / Business Dev.",
};

export function AiSummary({ lead }: { lead: Lead }) {
  const ai = parseAiAnalysis(lead.ai_analysis);
  if (!ai) return <span className="text-slate-400">—</span>;
  if (ai.error) return <span className="text-rose-600" title={display(ai.error)}>AI error</span>;
  const relevant = ai.relevant;
  const reason = display(ai.reason || ai.personalization || ai.text || "");
  return (
    <div className="space-y-0.5" title={reason}>
      {relevant !== undefined && <Badge value={relevant ? "RELEVANT" : "NOT RELEVANT"} />}
      {reason && <p className="line-clamp-2 text-xs text-slate-600">{reason}</p>}
    </div>
  );
}

export function SendStatus({ lead }: { lead: Lead }) {
  if (Number(lead.email_sent || 0) === 1) return <Badge value="SENT" title={lead.sent_at ? `Sent ${formatDate(lead.sent_at)}` : undefined} />;
  const { eligible, reasons } = sendEligibility(lead);
  return <Badge value={eligible ? "ELIGIBLE" : "NOT ELIGIBLE"} title={reasons.join("\n")} />;
}

/** Every database column, with readable renderers for the important ones. */
export function leadColumns(opts: { primary?: string[]; extra?: Column<Lead>[] } = {}): Column<Lead>[] {
  const primary = new Set(
    opts.primary || ["business_name", "website", "email", "email_status", "lead_score", "lead_status", "city", "state", "industry"],
  );
  const special: Record<string, Partial<Column<Lead>>> = {
    business_name: {
      header: "Business",
      render: (l) => <span className="font-medium text-slate-900">{l.business_name || "—"}</span>,
    },
    website: {
      render: (l) =>
        l.website ? (
          <a href={websiteHref(l.website)} target="_blank" rel="noreferrer" className="break-all text-brand-700 hover:underline" onClick={(e) => e.stopPropagation()}>
            {l.website.replace(/^https?:\/\//, "").replace(/\/$/, "")}
          </a>
        ) : (
          <span className="text-slate-400">—</span>
        ),
    },
    email: { render: (l) => (l.email ? <span className="break-all">{l.email}</span> : <span className="text-slate-400">—</span>) },
    email_status: { header: "Verification", render: (l) => <Badge value={l.email_status} /> },
    lead_status: { header: "Qualification", render: (l) => <Badge value={l.lead_status} /> },
    lead_score: { header: "Score", render: (l) => <ScoreBar score={l.lead_score} />, value: (l) => Number(l.lead_score || 0) },
    email_sent: { header: "Email Sent", render: (l) => <SendStatus lead={l} />, value: (l) => Number(l.email_sent || 0) },
    ai_analysis: { header: "AI Analysis", render: (l) => <AiSummary lead={l} />, value: (l) => display(l.ai_analysis) },
    created_at: { render: (l) => formatDate(l.created_at) },
    updated_at: { render: (l) => formatDate(l.updated_at) },
    sent_at: { render: (l) => formatDate(l.sent_at) },
    id: { header: "ID", value: (l) => Number(l.id || 0) },
    recipient_type: {
      header: "Recipient Type",
      value: (l) => RECIPIENT_LABELS[String(l.recipient_type || "")] || "",
      render: (l) =>
        l.recipient_type ? (
          <span title={l.recipient_type_evidence || undefined}>
            {RECIPIENT_LABELS[l.recipient_type] || l.recipient_type}
            {l.recipient_type_source === "default" && <span className="ml-1 text-xs text-amber-600">(unconfirmed)</span>}
          </span>
        ) : (
          <span className="text-slate-400">—</span>
        ),
    },
    prospect_fit: {
      header: "Fit",
      render: (l) => (l.prospect_fit ? <Badge value={l.prospect_fit} title={l.fit_reason || undefined} /> : <span className="text-slate-400">—</span>),
    },
    proposal_category: { header: "Proposal", render: (l) => l.proposal_category || <span className="text-slate-400">—</span> },
  };

  const cols: Column<Lead>[] = LEAD_FIELDS.map((f) => {
    const key = String(f);
    return {
      key,
      header: titleCase(key),
      hidden: !primary.has(key),
      ...(special[key] || {}),
    } as Column<Lead>;
  });

  // Keep the primary columns first, in the requested order.
  const order = opts.primary || [];
  cols.sort((a, b) => {
    const ia = order.indexOf(a.key);
    const ib = order.indexOf(b.key);
    return (ia === -1 ? 999 : ia) - (ib === -1 ? 999 : ib);
  });

  return [...cols, ...(opts.extra || [])];
}

export const proposalColumns: Column<Lead>[] = [
  { key: "proposal_lead_quality", header: "Proposal Lead Quality" },
  { key: "proposal_lead_quality_score", header: "Proposal Quality Score" },
  { key: "proposal_lead_quality_reasons", header: "Quality Reasons", hidden: true },
  { key: "recommended_proposal", header: "Recommended Proposal" },
  { key: "recommended_proposal_id", header: "Proposal ID", hidden: true },
  { key: "proposal_relevance_score", header: "Proposal Relevance" },
  { key: "relevant_proposal_lines", header: "Relevant Proposal Lines", hidden: true },
  { key: "competitor_signals", header: "Competitor Signals", hidden: true },
  { key: "proposal_matches", header: "All Proposal Matches", hidden: true },
  { key: "proposal_analysis_error", header: "Proposal Error", hidden: true },
  { key: "last_error", header: "Enrichment Error", hidden: true },
];

export function LeadDrawer({ lead, onClose, generated }: { lead: Lead | null; onClose: () => void; generated?: { subject: string; body: string; status: string; created_at: string } | null }) {
  useEffect(() => {
    if (!lead) return;
    const previousOverflow = document.body.style.overflow;
    const previousHtmlOverflow = document.documentElement.style.overflow;
    const previousPaddingRight = document.body.style.paddingRight;
    const scrollbarWidth = window.innerWidth - document.documentElement.clientWidth;
    document.body.classList.add("popup-open");
    document.body.style.overflow = "hidden";
    document.documentElement.style.overflow = "hidden";
    if (scrollbarWidth > 0) document.body.style.paddingRight = `${scrollbarWidth}px`;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = previousOverflow;
      document.documentElement.style.overflow = previousHtmlOverflow;
      document.body.style.paddingRight = previousPaddingRight;
      document.body.classList.remove("popup-open");
    };
  }, [lead, onClose]);

  if (!lead) return null;
  const portalTarget = typeof document !== "undefined" ? document.body : null;
  if (!portalTarget) return null;
  const ai = parseAiAnalysis(lead.ai_analysis);
  const elig = sendEligibility(lead);
  const extraKeys = Object.keys(lead).filter((k) => !LEAD_FIELDS.includes(k as keyof Lead));

  return createPortal((
    <div data-popup-overlay="lead-drawer" className="fixed inset-0 z-[1000] flex items-stretch justify-end overflow-hidden overscroll-contain bg-slate-900/30" onClick={onClose}>
      <aside
        data-popup-drawer
        className="flex h-full max-h-screen min-h-0 w-full max-w-xl flex-col overflow-hidden overscroll-contain bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
        aria-label="Lead details"
      >
        <div className="z-10 shrink-0 flex items-start justify-between gap-4 border-b border-slate-200 bg-white px-6 py-4">
          <div>
            <h3 className="text-lg font-semibold text-slate-900">{lead.business_name || "Lead"}</h3>
            <div className="mt-1 flex flex-wrap gap-1.5">
              <Badge value={lead.lead_status} />
              <Badge value={lead.email_status} />
              <SendStatus lead={lead} />
            </div>
          </div>
          <button onClick={onClose} className="rounded p-1 text-slate-500 hover:bg-slate-100" aria-label="Close">
            ✕
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-6 overflow-y-auto overscroll-contain px-6 py-5 text-sm">
          {!elig.eligible && Number(lead.email_sent || 0) !== 1 && (
            <div className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
              <p className="mb-1 font-semibold text-slate-700">Not eligible for sending:</p>
              <ul className="list-disc pl-4">
                {elig.reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            </div>
          )}

          {ai && (
            <section>
              <h4 className="mb-2 font-semibold text-slate-900">AI Qualification</h4>
              <dl className="grid grid-cols-3 gap-x-3 gap-y-2">
                {Object.entries(ai).map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt className="text-slate-500">{titleCase(k)}</dt>
                    <dd className="col-span-2 whitespace-pre-wrap break-words text-slate-800">{display(v)}</dd>
                  </div>
                ))}
              </dl>
            </section>
          )}

          {generated && (
            <section>
              <h4 className="mb-2 font-semibold text-slate-900">
                Last generated email <span className="font-normal text-slate-500">({generated.status}, {formatDate(generated.created_at)})</span>
              </h4>
              <p className="mb-2 font-medium text-slate-800">{generated.subject}</p>
              <pre className="whitespace-pre-wrap rounded-lg bg-slate-50 p-3 font-sans text-slate-700">{generated.body}</pre>
            </section>
          )}

          <section>
            <h4 className="mb-2 font-semibold text-slate-900">All fields</h4>
            <dl className="grid grid-cols-3 gap-x-3 gap-y-2">
              {[...LEAD_FIELDS.map(String), ...extraKeys].map((k) => (
                <div key={k} className="contents">
                  <dt className="text-slate-500">{titleCase(k)}</dt>
                  <dd className="col-span-2 whitespace-pre-wrap break-words text-slate-800">{display(lead[k]) || <span className="text-slate-300">—</span>}</dd>
                </div>
              ))}
            </dl>
          </section>
        </div>
      </aside>
    </div>
  ), portalTarget);
}
