"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { DataTable } from "@/components/DataTable";
import { LeadDrawer, leadColumns, proposalColumns } from "@/components/leads";
import { JobPanel, StatsRow } from "@/components/shell";
import { Alert, Badge, Button, Card, Field, inputCls, PageHeader } from "@/components/ui";
import { useAppState, useJob } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import { useToast } from "@/components/toast";
import type { Job, LastSearch, Lead, QualifyResult } from "@/lib/types";

export default function QualifyView() {
  const { criteria, setCriteria, refreshStats, bumpData, jobIds, setJobId, config } = useAppState();
  const toast = useToast();
  const [startError, setStartError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [detail, setDetail] = useState<Lead | null>(null);
  const [lastSearch, setLastSearch] = useState<LastSearch | null>(null);

  const loadLastSearch = useCallback(() => {
    api
      .lastSearch()
      .then(setLastSearch)
      .catch(() => setLastSearch(null));
  }, []);

  useEffect(() => {
    loadLastSearch();
  }, [loadLastSearch]);

  const { job, error: pollError, running } = useJob<QualifyResult>(jobIds.qualify, (j: Job<QualifyResult>) => {
    if (j.status === "succeeded") {
      refreshStats();
      bumpData();
      loadLastSearch();
      toast.success("Qualification finished. New scores and statuses are in the table below.", "Qualify complete");
    }
  }, () => setJobId("qualify", undefined));

  const start = async () => {
    setStartError(null);
    setStarting(true);
    try {
      const j = await api.qualify({ keyword: criteria.keyword, state: criteria.state, city: criteria.city });
      setJobId("qualify", j.id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.activeJob) {
        setStartError(`Another operation (${e.activeJob.type}) is already running. Wait for it to finish.`);
        if (e.activeJob.type === "qualify") setJobId("qualify", e.activeJob.id);
      } else {
        setStartError(e instanceof ApiError ? e.message : String(e));
      }
    } finally {
      setStarting(false);
    }
  };

  const result = job?.status === "succeeded" ? job.result : null;
  const run = lastSearch?.run || null;
  const batchCount = lastSearch?.leads.length ?? 0;

  return (
    <>
      <PageHeader
        title="Qualify Leads"
        description="Qualifies the businesses from your most recent FIND BUSINESSES search: website enrichment and email extraction, proposal-engine analysis, email validation and lead scoring, then Gemini qualification for leads scoring 40 or more."
      />
      <StatsRow />

      <div className="mt-6 grid gap-6 xl:grid-cols-[380px_1fr]">
        <Card
          title="Scoring inputs"
          description="Lead scoring uses the current search keyword, state and city (same as the Streamlit sidebar)."
        >
          <div className="space-y-4">
            <Field label="Service / Keyword" htmlFor="q-keyword">
              <input id="q-keyword" className={inputCls} value={criteria.keyword} onChange={(e) => setCriteria({ keyword: e.target.value })} />
            </Field>
            <Field label="State" htmlFor="q-state" hint={<Link className="text-brand-700 underline" href="/search">Change on Find Businesses</Link>}>
              <input id="q-state" className={inputCls} value={criteria.state} disabled />
            </Field>
            <Field label="City (Optional)" htmlFor="q-city">
              <input id="q-city" className={inputCls} value={criteria.city} onChange={(e) => setCriteria({ city: e.target.value })} />
            </Field>

            {!criteria.keyword.trim() && (
              <Alert tone="warning">No keyword set. Leads will not receive the +20 keyword-match points.</Alert>
            )}
            {config && !config.configured.gemini && (
              <Alert tone="info">GEMINI_API_KEY is not set, so AI qualification will be skipped. Scoring still runs.</Alert>
            )}

            {run ? (
              <div className="rounded-lg bg-brand-50 p-3 text-xs leading-relaxed text-brand-800 ring-1 ring-inset ring-brand-100" data-testid="qualify-batch">
                <p className="font-semibold">Next up: your latest search</p>
                <p className="mt-1">
                  {run.keyword || "(no keyword)"} in {run.city || run.county}, {run.state} —{" "}
                  <strong>{batchCount}</strong> business{batchCount === 1 ? "" : "es"}.
                </p>
                <p className="mt-1 text-brand-700">Only these businesses are qualified. Earlier searches are left untouched.</p>
              </div>
            ) : lastSearch ? (
              <Alert tone="info">
                No search yet. Run{" "}
                <Link href="/search" className="font-semibold underline">
                  FIND BUSINESSES
                </Link>{" "}
                first — Qualify only processes the businesses from your latest search.
              </Alert>
            ) : null}

            <Button
              className="w-full"
              onClick={start}
              loading={starting || running}
              disabled={lastSearch !== null && !run}
              data-testid="qualify-button"
            >
              {running ? "Enriching, analyzing proposals, and scoring leads..." : "🎯 QUALIFY LEADS"}
            </Button>
            {startError && <Alert tone="error">{startError}</Alert>}

            <div className="rounded-lg bg-slate-50 p-3 text-xs leading-relaxed text-slate-600">
              <p className="mb-1 font-semibold text-slate-700">Scoring rules (unchanged)</p>
              Keyword +20 · State or city match +20 · Website +10 · Email +15 · Valid email +20 · Contact name +10 · Description/services +5.
              <br />
              <Badge value="QUALIFIED" /> ≥ 40 · <Badge value="REJECTED" /> &lt; 40
            </div>
          </div>
        </Card>

        <div className="min-w-0 space-y-4">
          <JobPanel job={job} error={pollError} title="Qualification run" />

          {result && (
            <>
              <Alert tone="success" title="Qualification complete.">
                Processed {result.processed} lead{result.processed === 1 ? "" : "s"}
                {typeof result.batch_total === "number" && ` of ${result.batch_total} in this search`}
                {result.skipped_sent > 0 && ` (skipped ${result.skipped_sent} already emailed)`}.{" "}
                {Object.entries(result.status_counts).map(([k, v]) => (
                  <span key={k} className="mr-2 inline-block">
                    <Badge value={`${k}: ${v}`} />
                  </span>
                ))}
                {!result.ai_enabled && " AI qualification was skipped (no Gemini key)."}{" "}
                <Link href="/leads" className="font-semibold underline">
                  Create a campaign from the qualified leads
                </Link>
              </Alert>
              <Card
                title="Qualification results"
                description="Includes the proposal-engine analysis, which (as in the original app) appears only in this run's results and is not saved to the database."
              >
                <DataTable
                  testId="qualify-results"
                  columns={[
                    ...leadColumns({ primary: ["business_name", "website", "email", "email_status", "lead_score", "lead_status", "ai_analysis"] }),
                    ...proposalColumns,
                  ]}
                  rows={result.leads}
                  rowKey={(l, i) => `${l.business_name}-${l.email}-${i}`}
                  onRowClick={setDetail}
                  initialSort={{ key: "lead_score", dir: "desc" }}
                  emptyMessage="There were no leads to qualify. Use FIND BUSINESSES first."
                />
              </Card>
            </>
          )}

          {!job && !pollError && (
            <Card>
              <p className="text-sm text-slate-500">
                Click <strong>QUALIFY LEADS</strong> to process the businesses from your latest search. Websites are scraped (up to 5 pages each), so this
                can take several minutes. You can leave this page; progress continues on the server.
              </p>
            </Card>
          )}
        </div>
      </div>

      <LeadDrawer lead={detail} onClose={() => setDetail(null)} />
    </>
  );
}
