"use client";

// Top-priority surfaces for the workspace landing page.
//
// 1. QualifiedLeadsCard — the output of the qualification process, shown first
//    at the top of the action area (progressive disclosure: click a row for the
//    full lead drawer).
// 2. ActiveSnapshotCard — campaigns and metrics active in the last 24 hours.

import Link from "next/link";
import { useMemo, useState } from "react";
import { DataTable } from "./DataTable";
import { LeadDrawer, leadColumns } from "./leads";
import { MiniStat, StatusPill } from "./crm";
import { Badge, Button, Card } from "./ui";
import type { CrmActive, Lead } from "@/lib/types";
import { formatDate } from "@/lib/format";

const PREVIEW_ROWS = 8;

export function QualifiedLeadsCard({
  leads,
  loading,
  error,
}: {
  leads: Lead[];
  loading?: boolean;
  error?: string | null;
}) {
  const [detail, setDetail] = useState<Lead | null>(null);
  const [showAll, setShowAll] = useState(false);

  const qualified = useMemo(
    () => leads.filter((l) => String(l.lead_status || "").toUpperCase() === "QUALIFIED"),
    [leads],
  );
  const emailed = qualified.filter((l) => Number(l.email_sent || 0) === 1).length;
  const ready = qualified.length - emailed;

  return (
    <>
      <div id="qualified-leads-section" className="scroll-mt-6">
      <Card
        className="border-emerald-600/30 ring-1 ring-emerald-600/10"
        title={
          <span className="flex items-center gap-2">
            <span className="flex h-6 w-6 items-center justify-center rounded-md bg-emerald-600/15 text-sm text-emerald-800" aria-hidden="true">
              ◎
            </span>
            Qualified Leads Results
          </span>
        }
        description="The output of your qualification process — the primary focus of this workspace."
        actions={
          <div className="flex items-center gap-2">
            <Badge value={`${qualified.length} QUALIFIED`} />
            <Link href="/#qualified-leads-section" className="text-sm font-medium text-brand-700 hover:underline" data-testid="view-qualified-leads">
              View Qualified Leads
            </Link>
          </div>
        }
      >
        {error ? (
          <p className="text-sm text-rose-700">{error}</p>
        ) : qualified.length === 0 ? (
          <div className="rounded-lg bg-slate-50 p-4 text-sm text-slate-600">
            No qualified leads yet. Run{" "}
            <Link href="/leads" className="font-semibold text-brand-700 underline">
              FIND &amp; QUALIFY LEADS
            </Link>{" "}
            to populate this list.
          </div>
        ) : (
          <>
            <div className="mb-4 grid grid-cols-3 gap-3">
              <MiniStat label="Qualified" value={qualified.length} />
              <MiniStat label="Emailed" value={emailed} />
              <MiniStat label="Ready to send" value={ready} />
            </div>
            <DataTable
              testId="qualified-leads"
              columns={leadColumns({ primary: ["business_name", "website", "email", "email_status", "lead_score", "lead_status"] })}
              rows={showAll ? qualified : qualified.slice(0, PREVIEW_ROWS)}
              rowKey={(l, i) => `${l.business_name}-${l.email}-${i}`}
              onRowClick={setDetail}
              initialSort={{ key: "lead_score", dir: "desc" }}
              searchable={false}
              loading={loading}
              emptyMessage="No qualified leads."
            />
            {qualified.length > PREVIEW_ROWS && (
              <div className="mt-3 text-center">
                <Button variant="secondary" onClick={() => setShowAll((v) => !v)}>
                  {showAll ? `Show top ${PREVIEW_ROWS}` : `Show all ${qualified.length}`}
                </Button>
              </div>
            )}
          </>
        )}
      </Card>
      </div>
      <LeadDrawer lead={detail} onClose={() => setDetail(null)} />
    </>
  );
}

export function ActiveSnapshotCard({ active, loading }: { active: CrmActive | null; loading?: boolean }) {
  return (
    <Card
      title="Active in the last 24 hours"
      description={active ? `Since ${formatDate(active.since)}` : "Campaigns that sent in the last 24 hours."}
      actions={
        <Link href="/crm/calendar" className="text-sm font-medium text-brand-700 hover:underline">
          Calendar archive →
        </Link>
      }
    >
      {!active ? (
        <p className="text-sm text-slate-500">{loading ? "Loading activity…" : "No activity data."}</p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <MiniStat label="Active campaigns" value={active.summary.campaigns} />
            <MiniStat label="Sent (24h)" value={active.summary.sent} hint={`${active.summary.failed} failed`} />
            <MiniStat label="Bounces (24h)" value={active.summary.bounces} hint={`${active.summary.bounce_rate}%`} />
            <MiniStat label="Spam (24h)" value={active.summary.spam_reports} hint={`${active.summary.spam_rate}%`} />
          </div>
          {active.campaigns.length > 0 && (
            <ul className="mt-4 divide-y divide-slate-100 text-sm">
              {active.campaigns.slice(0, 5).map((c) => (
                <li key={c.campaign_id} className="flex items-center justify-between gap-3 py-2">
                  <div className="min-w-0">
                    <p className="truncate font-medium text-slate-800">{c.name || c.campaign_id}</p>
                    <p className="text-xs text-slate-500">
                      {c.sent} sent · {c.failed} failed · last {formatDate(c.last_sent_at)}
                    </p>
                  </div>
                  <StatusPill status={c.status} />
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </Card>
  );
}
