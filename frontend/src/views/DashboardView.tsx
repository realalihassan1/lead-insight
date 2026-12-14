"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { StatsRow } from "@/components/shell";
import { Alert, Badge, Card, Tabs } from "@/components/ui";
import { Reveal } from "@/components/motion";
import { ExportControls } from "@/components/ExportControls";
import { ActiveSnapshotCard, QualifiedLeadsCard } from "@/components/qualified";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { CampaignSummary, CrmActive, Lead } from "@/lib/types";
import { formatDate } from "@/lib/format";
import { useAuth } from "@/components/auth-provider";
import { displayName, useNotifications } from "@/components/notifications";

const WORKFLOW = [
  {
    href: "/leads",
    title: "Find Businesses",
    text: "Search Foursquare, OpenStreetMap and Overture Maps at once, then set up a campaign for the businesses you choose.",
    color: "bg-brand-700",
    icon: "⌕",
  },
  {
    href: "/website-outreach",
    title: "Website Outreach",
    text: "Analyze a company's website and write a context-based email for that one business.",
    color: "bg-emerald-600",
    icon: "🌐",
  },
  {
    href: "/manual-email",
    title: "Manual Email",
    text: "Write a careful introduction to ONEXA for a recipient you already know.",
    color: "bg-amber-400",
    icon: "✎",
  },
  {
    href: "/history",
    title: "Campaign History",
    text: "Review every campaign, its emails, deliverability and safety status.",
    color: "bg-red-600",
    icon: "⟲",
  },
];

const STATUS_BAR: Record<string, string> = {
  QUALIFIED: "bg-emerald-600",
  READY: "bg-emerald-600",
  REVIEW: "bg-amber-400",
  REJECTED: "bg-red-600",
  SENT: "bg-brand-600",
  NEW: "bg-brand-300",
};

export default function DashboardView() {
  const { config, dataVersion } = useAppState();
  const { user } = useAuth();
  const { pending, openPanel } = useNotifications();
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [active, setActive] = useState<CrmActive | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState("status");
  const [dismissedRequest, setDismissedRequest] = useState<number | null>(null);

  const latestRequest = user?.role === "admin" ? pending[0] : undefined;

  // Remember a dismissal for this specific request so the popup does not
  // reappear on every render or reload within the session.
  useEffect(() => {
    if (!latestRequest) return;
    try {
      if (sessionStorage.getItem(`cubix.regpopup.${latestRequest.id}`) === "1") {
        setDismissedRequest(latestRequest.id);
      }
    } catch {
      /* storage unavailable — show it */
    }
  }, [latestRequest]);

  const dismissPopup = (id: number) => {
    setDismissedRequest(id);
    try {
      sessionStorage.setItem(`cubix.regpopup.${id}`, "1");
    } catch {
      /* ignore */
    }
  };

  const showPopup =
    !!latestRequest && dismissedRequest !== latestRequest.id;

  useEffect(() => {
    Promise.all([api.leads(), api.history(), api.crmActive()])
      .then(([l, h, a]) => {
        setLeads(l.leads);
        setCampaigns(h.campaigns.slice(0, 5));
        setActive(a);
        setError(null);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, [dataVersion]);

  const counts: Record<string, number> = {};
  (leads || []).forEach((l) => {
    const k = l.lead_status || "NEW";
    counts[k] = (counts[k] || 0) + 1;
  });
  const total = leads?.length || 0;

  return (
    <>
      {showPopup && latestRequest && (
        <div
          role="status"
          data-testid="registration-popup"
          className="fixed bottom-4 right-4 z-40 w-[min(22rem,calc(100vw-2rem))] animate-fade-up rounded-2xl border border-slate-200 bg-white p-4 shadow-lift"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="text-xs font-semibold uppercase tracking-wider text-emerald-800">
                New registration request
              </p>
              <p className="mt-1 truncate font-semibold text-brand-900">
                {displayName(latestRequest)}
              </p>
              <p className="truncate text-xs text-slate-500">@{latestRequest.username}</p>
              <p className="mt-1 text-xs text-slate-400">
                {formatDate(latestRequest.created_at)}
                {pending.length > 1 ? ` · ${pending.length} pending` : ""}
              </p>
            </div>
            <button
              type="button"
              onClick={() => dismissPopup(latestRequest.id)}
              aria-label="Dismiss notification"
              data-testid="dismiss-registration-popup"
              className="shrink-0 rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
            >
              ✕
            </button>
          </div>
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              data-testid="view-registration-request"
              onClick={() => {
                dismissPopup(latestRequest.id);
                openPanel();
              }}
              className="inline-flex flex-1 items-center justify-center rounded-lg bg-brand-700 px-3 py-2 text-sm font-semibold text-white transition hover:bg-brand-800"
            >
              View Request
            </button>
            <button
              type="button"
              onClick={() => dismissPopup(latestRequest.id)}
              className="rounded-lg px-3 py-2 text-sm font-medium text-slate-600 ring-1 ring-inset ring-slate-300 transition hover:bg-slate-50"
            >
              Later
            </button>
          </div>
        </div>
      )}

      <section className="command-intro mb-6">
        <div>
          <p className="page-kicker">ONEXA INSIGHT <span aria-hidden="true">/</span> OVERVIEW</p>
          <h1>Pipeline overview</h1>
          <p>Monitor your prospecting pipeline and move the next opportunity forward.</p>
        </div>
        <div className="command-actions">
          <Link href="/leads" className="command-primary">Find businesses <span aria-hidden="true">↗</span></Link>
          <Link href="/campaign-queue" className="command-secondary">Open campaign queue</Link>
        </div>
      </section>

      <StatsRow />

      {error && (
        <div className="mt-6">
          <Alert tone="error" title="Could not load dashboard data">
            {error}
          </Alert>
        </div>
      )}

      {config && !config.configured.foursquare && (
        <div className="mt-6">
          <Alert tone="warning" title="FOURSQUARE_API_KEY is not set">
            Business search will fail until it is added to the backend .env file.
          </Alert>
        </div>
      )}

      {/* Top priority: the output of the qualification process, first in the action area. */}
      <Reveal className="mt-6">
        <QualifiedLeadsCard leads={leads || []} loading={leads === null && !error} error={error} />
      </Reveal>

      {/* Priority 2: what is active right now. */}
      <Reveal className="mt-6" delay={60}>
        <ActiveSnapshotCard active={active} loading={active === null && !error} />
      </Reveal>

      <p className="mt-6 text-xs font-semibold uppercase tracking-wider text-slate-500">
        Where to go
      </p>
      <Reveal className="mt-2 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {WORKFLOW.map((s) => (
          <Link
            key={s.href}
            href={s.href}
            className="group flex gap-3 rounded-2xl border border-slate-200/80 bg-white p-4 shadow-card transition hover:-translate-y-0.5 hover:border-brand-300 hover:shadow-lift"
          >
            <span
              className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-sm font-bold text-white ${s.color}`}
              aria-hidden="true"
            >
              {s.icon}
            </span>
            <span className="min-w-0">
              <span className="flex items-center gap-1 font-semibold text-brand-900">
                {s.title}
                <span
                  className="text-brand-400 transition group-hover:translate-x-0.5"
                  aria-hidden="true"
                >
                  →
                </span>
              </span>
              <span className="mt-0.5 block text-sm text-slate-500">{s.text}</span>
            </span>
          </Link>
        ))}
      </Reveal>

      {/* Secondary panels live in their own tabs so the primary view stays clean. */}
      <Reveal className="mt-8">
        <Tabs
          tabs={[
            { id: "status", label: "Lead status", badge: total || undefined },
            { id: "campaigns", label: "Recent campaigns", badge: campaigns.length || undefined },
            { id: "export", label: "Export" },
          ]}
          active={tab}
          onChange={setTab}
        />
        <div className="mt-4">
          {tab === "status" && (
            <Card
              title="Lead status breakdown"
              description="Current lead_status values in the database"
            >
              {total === 0 ? (
                <p className="text-sm text-slate-500">
                  No leads found yet. Use{" "}
                  <Link href="/leads" className="font-semibold text-brand-700 underline">
                    FIND &amp; QUALIFY LEADS
                  </Link>{" "}
                  to start.
                </p>
              ) : (
                <ul className="space-y-2">
                  {Object.entries(counts)
                    .sort((a, b) => b[1] - a[1])
                    .map(([k, v]) => (
                      <li key={k} className="flex items-center gap-3">
                        <span className="w-28">
                          <Badge value={k} />
                        </span>
                        <div className="h-2 flex-1 rounded-full bg-slate-100">
                          <div
                            className={`h-2 rounded-full ${STATUS_BAR[k] || "bg-brand-500"}`}
                            style={{ width: `${(v / total) * 100}%` }}
                          />
                        </div>
                        <span className="w-10 text-right text-sm tabular-nums text-slate-700">
                          {v}
                        </span>
                      </li>
                    ))}
                </ul>
              )}
            </Card>
          )}

          {tab === "campaigns" && (
            <Card
              title="Recent campaigns"
              actions={
                <Link
                  className="text-sm font-medium text-brand-700 hover:underline"
                  href="/history"
                >
                  View all
                </Link>
              }
            >
              {campaigns.length === 0 ? (
                <p className="text-sm text-slate-500">No campaigns yet.</p>
              ) : (
                <ul className="divide-y divide-slate-100 text-sm">
                  {campaigns.map((c) => (
                    <li key={c.campaign_id} className="flex items-center justify-between py-2">
                      <div>
                        <p className="font-medium text-slate-800">{c.name || c.campaign_id}</p>
                        <p className="text-xs text-slate-500">{formatDate(c.started_at)}</p>
                      </div>
                      <div className="flex gap-1">
                        {c.sent > 0 && <Badge value={`${c.sent} SENT`} />}
                        {c.dry_run > 0 && <Badge value={`${c.dry_run} DRY RUN`} />}
                        {c.failed > 0 && <Badge value={`FAILED ${c.failed}`} />}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}

          {tab === "export" && (
            <Card
              title="Export to Excel"
              description="Downloads a real .xlsx generated by the backend"
            >
              <ExportControls />
            </Card>
          )}
        </div>
      </Reveal>
    </>
  );
}
