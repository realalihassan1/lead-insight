"use client";

// Step 2 + 3 of the lead-to-campaign workflow. It lives inside the normal CRM
// shell (rendered by LeadGenView) so the user never leaves the workflow, and it
// reuses the same campaign APIs and shared components as the standalone
// Campaigns page: api.generateDrafts, api.drafts, api.approveMany,
// api.sendDrafts, DraftEditor, SendConfirmModal and useDraftSender.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { DataTable } from "@/components/DataTable";
import { CampaignSettingsFields } from "@/components/campaign-form";
import { ContactBadge, DraftEditor, SendConfirmModal, SendResultCard, StatusBadge, useDraftSender } from "@/components/drafts";
import { leadColumns } from "@/components/leads";
import { JobPanel } from "@/components/shell";
import { Alert, Badge, Button, Card, cx, Metric, PageHeader, Stepper, Toggle } from "@/components/ui";
import { useToast } from "@/components/toast";
import { useAppState, useJob } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { Draft, DraftStatus, GenerateResult, Lead, Proposal, RecipientType, SenderAccount } from "@/lib/types";

const MAX_GENERATE = 100;

const STEPS = ["Find Businesses", "Select Leads", "Review Emails"];

const TABS: { key: DraftStatus; label: string; hint: string }[] = [
  { key: "APPROVED", label: "Ready to send", hint: "Passed every check. Tick the ones to send, or open one to read or edit it." },
  { key: "AWAITING_REVIEW", label: "Needs attention", hint: "These need a look first (AI failed, possible competitor, a claim to reword…)." },
  { key: "SENT", label: "Sent", hint: "Accepted by the mail server." },
  { key: "FAILED", label: "Failed", hint: "Not sent. Open one to see why; reopen it to try again." },
  { key: "CANCELLED", label: "Cancelled", hint: "You chose not to send these." },
];

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

/** A lead can receive a campaign email only if it passes the same rules as /api/leads/sendable. */
function isSendable(l: Lead) {
  return (
    l.id != null &&
    ["WEBSITE", "EMAIL"].includes(String(l.business_lead_type || "")) &&
    ["VALID", "VERIFIED"].includes(String(l.email_status || "").toUpperCase()) &&
    String(l.email || "").trim().length > 0 &&
    !Number(l.email_sent || 0)
  );
}

export default function CampaignSetupView({
  leads,
  onBack,
  initialLeadIds,
  searchCriteria,
}: {
  leads: Lead[];
  onBack: () => void;
  /**
   * Leads to look up existing drafts for on mount. Used when the workflow is
   * started from Recent Qualified Leads: if that lead already has a draft we
   * open it instead of asking the user to write a duplicate.
   */
  initialLeadIds?: number[];
  searchCriteria?: { keyword?: string; state?: string; county?: string } | null;
}) {
  const { dryRun, setDryRun, config, jobIds, setJobId } = useAppState();
  const router = useRouter();
  const toast = useToast();
  const maxRun = config?.max_emails_per_run ?? 100;

  // Split the qualified leads from the run into recipients we can email and
  // the ones we cannot, so the user sees exactly why a lead is missing.
  const sendable = useMemo(() => leads.filter(isSendable), [leads]);
  const noEmail = useMemo(() => leads.filter((l) => !isSendable(l)), [leads]);

  const [phase, setPhase] = useState<"setup" | "emails">("setup");
  const [accounts, setAccounts] = useState<SenderAccount[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [recipientTypes, setRecipientTypes] = useState<RecipientType[]>([]);
  const [refError, setRefError] = useState<string | null>(null);

  const [selectedLeads, setSelectedLeads] = useState<Set<string | number>>(
    () => new Set(sendable.map((l) => l.id as number)),
  );
  const [settings, setSettings] = useState<{
    campaignName: string;
    proposal: string;
    tone: string;
    account: number | "";
    recipientType: string;
  }>(() => ({
    campaignName: [searchCriteria?.keyword, searchCriteria?.state, searchCriteria?.county].filter(Boolean).join(" / "),
    proposal: "auto",
    tone: "",
    account: "",
    recipientType: "auto",
  }));
  const [genError, setGenError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [campaignId, setCampaignId] = useState<string | null>(null);
  const [createdIds, setCreatedIds] = useState<number[]>([]);
  // Leads we asked to write for. Needed when generation skips every lead
  // because an open draft already exists: there is no new campaign id then,
  // so we still have to find and show those existing drafts.
  const [genLeadIds, setGenLeadIds] = useState<number[]>(initialLeadIds || []);

  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [draftsLoading, setDraftsLoading] = useState(false);
  const [draftsError, setDraftsError] = useState<string | null>(null);
  const [tab, setTab] = useState<DraftStatus>("APPROVED");
  const [editorId, setEditorId] = useState<number | null>(null);
  const [bulkMsg, setBulkMsg] = useState<{ tone: "success" | "warning"; text: string } | null>(null);
  const [approving, setApproving] = useState(false);
  const [selectedReady, setSelectedReady] = useState<Set<string | number>>(new Set());
  const [confirmIds, setConfirmIds] = useState<number[] | null>(null);
  // Only show a send result the user triggered here, never a persisted one
  // from an earlier session or another campaign.
  const [sendStarted, setSendStarted] = useState(false);

  // Only react to the generation job this view started, never to a finished
  // job left behind by the standalone Campaigns page.
  const myJobId = useRef<string | null>(null);

  const loadRefs = useCallback(async () => {
    try {
      const [a, p, t] = await Promise.all([api.accounts(), api.proposals(), api.recipientTypes()]);
      setAccounts(a.accounts);
      setProposals(p.proposals);
      setRecipientTypes(t.types);
      setSettings((s) => (s.account === "" && a.default_id ? { ...s, account: a.default_id } : s));
      setRefError(null);
    } catch (e) {
      setRefError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    loadRefs();
  }, [loadRefs]);

  // Adopt a generation that is still running (e.g. the user reloaded), and
  // discard stale finished job ids so an old result cannot hijack this view.
  useEffect(() => {
    let cancelled = false;
    const settle = async (kind: "drafts" | "send", id: string | undefined) => {
      if (!id) return;
      try {
        const j = await api.job(id);
        if (cancelled) return;
        if (j.status === "running" || j.status === "queued") {
          if (kind === "drafts") myJobId.current = id;
        } else {
          setJobId(kind, undefined);
        }
      } catch {
        if (!cancelled) setJobId(kind, undefined);
      }
    };
    settle("drafts", jobIds.drafts);
    settle("send", jobIds.send);
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const loadDrafts = useCallback(async () => {
    if (!campaignId && createdIds.length === 0 && genLeadIds.length === 0) return;
    setDraftsLoading(true);
    try {
      const r = await api.drafts(undefined, campaignId || undefined);
      let list = r.drafts;
      if (!campaignId) {
        const wanted = new Set<number>([...createdIds, ...genLeadIds]);
        list = list.filter((d) => wanted.has(d.lead_id));
      }
      setDrafts(list);
      setDraftsError(null);
    } catch (e) {
      setDraftsError(errMsg(e));
    } finally {
      setDraftsLoading(false);
    }
  }, [campaignId, createdIds, genLeadIds]);

  useEffect(() => {
    loadDrafts();
  }, [loadDrafts]);

  // Started from Recent Qualified Leads for a lead that already has a draft:
  // open that draft instead of showing an empty setup form. Only once, and only
  // when this view has not written emails itself, so the user can still go back
  // to the setup step afterwards.
  const autoOpenedDraft = useRef(false);
  const generatedHere = useRef(false);
  useEffect(() => {
    if (autoOpenedDraft.current) return;
    if (generatedHere.current) return;
    if (!initialLeadIds?.length) return;
    if (phase !== "setup" || drafts.length === 0) return;
    autoOpenedDraft.current = true;
    setPhase("emails");
    setTab(drafts.some((d) => d.status === "APPROVED") ? "APPROVED" : "AWAITING_REVIEW");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialLeadIds, drafts.length, phase]);

  // True once this view has written (or tried to write) emails for these
  // leads. Covers the case where every lead already had an open draft, so no
  // new campaign id came back but drafts still exist.
  const hasWritten =
    !!campaignId || createdIds.length > 0 || (genLeadIds.length > 0 && drafts.length > 0);

  const genJob = useJob<GenerateResult>(
    jobIds.drafts,
    (j) => {
      if (j.id !== myJobId.current) return;
      if (j.status !== "succeeded" || !j.result) return;
      const r = j.result;
      setCampaignId(r.campaign_id);
      setCreatedIds(r.created);
      setPhase("emails");
      setTab(r.ready_count === 0 && r.created_count > 0 ? "AWAITING_REVIEW" : "APPROVED");
      if (r.created_count === 0) {
        toast.warning(
          r.skipped.length
            ? `No new emails written — ${r.skipped.length} lead${r.skipped.length === 1 ? "" : "s"} already had an open draft. Showing the existing drafts.`
            : "No new emails were written.",
          "Nothing new to write",
        );
      } else {
        toast.success(
          `${r.created_count} email${r.created_count === 1 ? "" : "s"} written · ${r.ready_count} ready to send.`,
          "Drafts generated",
        );
      }
    },
    () => setJobId("drafts", undefined),
  );

  const sender = useDraftSender(() => {
    setSelectedReady(new Set());
    loadDrafts();
  });

  const generate = async () => {
    setGenError(null);
    const ids = sendable.filter((l) => selectedLeads.has(l.id as number)).map((l) => l.id as number);
    if (!ids.length) {
      setGenError("Select at least one lead with a valid email.");
      return;
    }
    if (ids.length > MAX_GENERATE) {
      setGenError(`Select at most ${MAX_GENERATE} leads at a time.`);
      return;
    }
    const selectedCategories = new Set(sendable.filter((lead) => ids.includes(Number(lead.id))).map((lead) => lead.business_lead_type));
    if ([...selectedCategories].some((value) => !["WEBSITE", "EMAIL"].includes(String(value)))) {
      setGenError("Only Website Leads and Email Leads can be selected for email campaigns.");
      return;
    }
    setGenerating(true);
    generatedHere.current = true;
    setGenLeadIds(ids);
    try {
      const job = await api.generateDrafts({
        lead_ids: ids,
        channel: undefined,
        discovery: true,
        sender_account_id: settings.account === "" ? null : settings.account,
        recipient_type: settings.recipientType,
        proposal_id: settings.proposal,
        campaign_name: settings.campaignName.trim(),
        ...(searchCriteria ? { search_criteria: searchCriteria } : {}),
        tone: settings.tone,
      });
      myJobId.current = job.id;
      setJobId("drafts", job.id);
      toast.success(`Draft generation started for ${ids.length} lead${ids.length === 1 ? "" : "s"}. All generated drafts require individual review.`, "Drafts queued");
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.activeJob) {
        setGenError(`Another operation (${e.activeJob.type}) is already running. Wait for it to finish.`);
      } else {
        setGenError(errMsg(e));
      }
    } finally {
      setGenerating(false);
    }
  };

  const markAllReady = async () => {
    const ids = tabRows.map((d) => d.id);
    if (!ids.length) return;
    setApproving(true);
    setBulkMsg(null);
    try {
      const r = await api.approveMany(ids);
      setBulkMsg(
        r.failed.length
          ? {
              tone: "warning",
              text: `${r.approved.length} marked ready. ${r.failed.length} can’t be sent yet: ${r.failed.map((f) => f.reason).join(" · ")}`,
            }
          : { tone: "success", text: `${r.approved.length} email(s) marked ready to send.` },
      );
      loadDrafts();
    } catch (e) {
      setBulkMsg({ tone: "warning", text: errMsg(e) });
    } finally {
      setApproving(false);
    }
  };

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const d of drafts) {
      const k = d.status === "DRAFT" ? "AWAITING_REVIEW" : d.status;
      c[k] = (c[k] || 0) + 1;
    }
    return c;
  }, [drafts]);

  const tabRows = useMemo(
    () =>
      drafts.filter((d) =>
        tab === "AWAITING_REVIEW" ? d.status === "AWAITING_REVIEW" || d.status === "DRAFT" : d.status === tab,
      ),
    [drafts, tab],
  );
  const ready = useMemo(() => drafts.filter((d) => d.status === "APPROVED"), [drafts]);
  const readySelected = ready.filter((d) => selectedReady.has(d.id));
  const accountById = useMemo(() => new Map(accounts.map((a) => [a.id, a])), [accounts]);
  const currentTab = TABS.find((t) => t.key === tab)!;

  const genResult =
    genJob.job?.status === "succeeded" && genJob.job.id === myJobId.current ? genJob.job.result : null;
  const confirmDrafts = (confirmIds || []).map((id) => drafts.find((d) => d.id === id)).filter(Boolean) as Draft[];

  // ---------------------------------------------------------------- setup
  if (phase === "setup") {
    return (
      <>
        <PageHeader
          title="Campaign settings & email writing"
          description="Confirm recipients and campaign settings, then write personalized emails. Every email goes to review before any send."
          actions={
            <Button variant="secondary" onClick={onBack} data-testid="back-to-search">
              ← Back to Find &amp; Qualify Leads
            </Button>
          }
        />
        <Stepper steps={STEPS} current={2} className="mb-6" />

        {refError && (
          <div className="mb-4">
            <Alert tone="error">{refError}</Alert>
          </div>
        )}

        <div className="space-y-6">
          <div className="space-y-6">
            <Card title="Campaign settings" description="Applied to every email in this campaign.">
              <div className="space-y-4">
                <CampaignSettingsFields
                  value={settings}
                  onChange={(patch) => setSettings((s) => ({ ...s, ...patch }))}
                  proposals={proposals}
                  accounts={accounts}
                  recipientTypes={recipientTypes}
                  disabled={generating || genJob.running}
                  idPrefix="setup"
                />

                {hasWritten ? (
                  <>
                    <Alert tone="success" title="Emails already written">
                      This campaign already has emails. Open them to review or send — writing again would create a
                      duplicate campaign.
                    </Alert>
                    <Button className="w-full" onClick={() => setPhase("emails")} data-testid="view-emails">
                      View written emails →
                    </Button>
                  </>
                ) : (
                  <>
                    <Button
                      className="w-full"
                      onClick={generate}
                      loading={generating || genJob.running}
                      disabled={selectedLeads.size === 0}
                      data-testid="write-emails"
                    >
                      Write emails for {selectedLeads.size} selected business{selectedLeads.size === 1 ? "" : "es"}
                    </Button>
                    {selectedLeads.size === 0 && (
                      <p className="text-xs text-slate-500">Tick at least one recipient in the list.</p>
                    )}
                  </>
                )}

                {genError && <Alert tone="error">{genError}</Alert>}
                {genJob.job?.status === "failed" && (
                  <Alert tone="error" title="Could not write the emails">
                    {genJob.job.error || "Unknown error."}
                  </Alert>
                )}
              </div>
            </Card>

            {/* Live progress while the emails are being written, so the wait
                is visible instead of just a spinner on the button. */}
            <JobPanel job={genJob.job} error={genJob.error} title="Writing emails" />

            <Card title="Sending accounts" description="Limits and status for today.">
              {accounts.length === 0 ? (
                <p className="text-sm text-slate-500">No sending account yet. Add one in Settings.</p>
              ) : (
                <ul className="space-y-3 text-sm">
                  {accounts.map((a) => (
                    <li key={a.id} className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="truncate font-medium text-slate-800">{a.label}</p>
                        <p className="truncate text-xs text-slate-500">{a.from_email}</p>
                        <p className="text-xs text-slate-500">
                          {a.sent_today}/{a.effective_daily_limit} today{a.warmup_enabled ? " · warm-up" : ""}
                        </p>
                      </div>
                      <Badge value={a.status} title={a.blocked_reason || undefined} />
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>

          <div className="min-w-0 space-y-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3" data-testid="setup-summary">
              <Metric label="Qualified Leads" value={leads.length} tone="good" />
              <Metric label="Ready to Email" value={sendable.length} accentColor="bg-emerald-600" />
              <Metric label="No Email" value={noEmail.length} tone={noEmail.length ? "warn" : "default"} />
            </div>

            {noEmail.length > 0 && (
              <Alert tone="warning" title={`${noEmail.length} qualified lead${noEmail.length === 1 ? "" : "s"} can’t be emailed`}>
                These leads qualified but have no valid email address, so they are not included in the campaign. You can
                still reach them from Business Overview.
              </Alert>
            )}

            <Card
              title={`Recipients (${sendable.length})`}
              description="Qualified leads with a valid email. Untick any you do not want in this campaign."
            >
              <DataTable
                testId="setup-recipients"
                selectable
                selected={selectedLeads}
                onSelectedChange={setSelectedLeads}
                toolbar={
                  <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
                    <input
                      type="checkbox"
                      aria-label="Select all recipients"
                      data-testid="select-all-recipients"
                      checked={sendable.length > 0 && sendable.every((l) => selectedLeads.has(l.id as number))}
                      onChange={(e) =>
                        setSelectedLeads(
                          e.target.checked ? new Set(sendable.map((l) => l.id as number)) : new Set(),
                        )
                      }
                    />
                    Select all
                  </label>
                }
                columns={leadColumns({
                  primary: ["business_name", "email", "email_status", "proposal_category", "prospect_fit", "lead_score", "city", "state"],
                })}
                rows={sendable}
                rowKey={(l, i) => l.id ?? i}
                initialSort={{ key: "lead_score", dir: "desc" }}
                emptyMessage="No qualified lead has a valid email yet, so there is nothing to send. Try another search or verify emails first."
              />
            </Card>
          </div>
        </div>
      </>
    );
  }

  // --------------------------------------------------------------- emails
  return (
    <>
      <PageHeader
        title="Write Emails"
        description="Review each email, fix anything that needs attention, then send — or dry run first. Nothing is sent until you confirm."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" onClick={() => setPhase("setup")} data-testid="back-to-setup">
              ← Back to campaign setup
            </Button>
            <Button variant="secondary" onClick={onBack} data-testid="back-to-search">
              ← Back to Find &amp; Qualify Leads
            </Button>
          </div>
        }
      />
      <Stepper steps={STEPS} current={3} className="mb-6" />

      <div className="mb-4 space-y-3">
        <JobPanel job={genJob.job} error={genJob.error} title="Writing emails" />
        <JobPanel
          job={sender.job.job}
          error={sender.job.error}
          title={sender.job.job?.params?.dry_run === false ? "Sending" : "Dry run"}
        />
        {genResult && (
          <Alert
            tone={genResult.created_count ? "success" : "warning"}
            title={`${genResult.created_count} email(s) written${genResult.campaign_name ? ` in “${genResult.campaign_name}”` : ""}`}
          >
            {genResult.created_count > 0 && (
              <p>
                {genResult.ready_count} ready to send · {genResult.needs_attention_count} need attention
              </p>
            )}
            {genResult.skipped.length > 0 && (
              <details>
                <summary className="cursor-pointer">{genResult.skipped.length} skipped</summary>
                <ul className="mt-1 list-disc pl-4">
                  {genResult.skipped.map((s) => (
                    <li key={s.lead_id}>
                      {s.business || `Lead ${s.lead_id}`}: {s.reason}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </Alert>
        )}
        {sendStarted && sender.result && <SendResultCard result={sender.result} />}
      </div>

      <div className="grid gap-6 xl:grid-cols-[360px_1fr]">
        <div className="space-y-6">
          <Card title="Send" description={`Tick emails in “Ready to send”. At most ${maxRun} per run.`}>
            <div className="space-y-4">
              <Toggle id="setup-dry-run" checked={dryRun} onChange={setDryRun} label="Dry Run (practice, nothing is sent)" />
              <p
                className={cx(
                  "rounded-lg px-3 py-2 text-xs",
                  dryRun ? "bg-brand-50 text-brand-800" : "bg-red-50 text-[#7f1d1d]",
                )}
              >
                {dryRun
                  ? "Dry Run: nothing is sent; the emails are only logged in history and stay ready."
                  : "LIVE: real emails are sent. You will see every recipient and email before confirming."}
              </p>
              <Button
                className="w-full"
                variant={dryRun ? "primary" : "danger"}
                disabled={readySelected.length === 0 || readySelected.length > maxRun}
                loading={sender.starting || sender.job.running}
                onClick={() => setConfirmIds(readySelected.map((d) => d.id))}
                data-testid="send-button"
              >
                📧 {dryRun ? "Dry run" : "Send"} {readySelected.length} email{readySelected.length === 1 ? "" : "s"}…
              </Button>
              {readySelected.length > maxRun && <Alert tone="warning">Select at most {maxRun} emails per run.</Alert>}
              {ready.length > 0 && readySelected.length === 0 && (
                <button
                  className="text-xs font-medium text-brand-700 underline"
                  onClick={() => {
                    setTab("APPROVED");
                    setSelectedReady(new Set(ready.slice(0, maxRun).map((d) => d.id)));
                  }}
                >
                  Select the first {Math.min(maxRun, ready.length)} ready email(s)
                </button>
              )}
              {sender.error && <Alert tone="error">{sender.error}</Alert>}
            </div>
          </Card>
        </div>

        <div className="min-w-0 space-y-6">
          <Card
            title="Emails"
            description={currentTab.hint}
            actions={
              <Button variant="secondary" onClick={loadDrafts} loading={draftsLoading}>
                Refresh
              </Button>
            }
          >
            <div className="mb-4 flex flex-wrap gap-1 border-b border-slate-200" role="tablist">
              {TABS.map((t) => (
                <button
                  key={t.key}
                  role="tab"
                  aria-selected={tab === t.key}
                  onClick={() => setTab(t.key)}
                  className={cx(
                    "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
                    tab === t.key
                      ? "border-brand-600 text-brand-700"
                      : "border-transparent text-slate-500 hover:text-slate-700",
                  )}
                >
                  {t.label}{" "}
                  <span className="ml-1 rounded bg-slate-100 px-1.5 text-xs text-slate-600">{counts[t.key] || 0}</span>
                </button>
              ))}
            </div>

            {tab === "AWAITING_REVIEW" && tabRows.length > 0 && (
              <div className="mb-4 flex flex-wrap items-center gap-3">
                <Button variant="success" onClick={markAllReady} loading={approving}>
                  ✓ Mark all {tabRows.length} ready to send
                </Button>
                <span className="text-xs text-slate-500">
                  Only after you have read them. Emails with a blocking problem stay here.
                </span>
              </div>
            )}
            {bulkMsg && (
              <div className="mb-4">
                <Alert tone={bulkMsg.tone} onClose={() => setBulkMsg(null)}>
                  {bulkMsg.text}
                </Alert>
              </div>
            )}

            <DataTable<Draft>
              testId="setup-drafts"
              rows={tabRows}
              rowKey={(d) => d.id}
              loading={draftsLoading}
              error={draftsError}
              onRowClick={(d) => setEditorId(d.id)}
              selectable={tab === "APPROVED"}
              selected={selectedReady}
              onSelectedChange={setSelectedReady}
              emptyMessage={
                tab === "APPROVED"
                  ? "No emails ready to send yet. Check “Needs attention”."
                  : tab === "AWAITING_REVIEW"
                    ? "Nothing needs attention."
                    : "Nothing here."
              }
              columns={[
                {
                  key: "recipient_email",
                  header: "To",
                  render: (d) => (
                    <div className="min-w-0">
                      <p className="font-medium text-slate-900">{d.business_name || "—"}</p>
                      <p className="break-all text-xs text-slate-500">{d.recipient_email}</p>
                    </div>
                  ),
                },
                {
                  key: "proposal_category",
                  header: "Service",
                  render: (d) => d.proposal_category || <span className="text-slate-400">General</span>,
                },
                { key: "subject", header: "Subject", render: (d) => <span className="line-clamp-2">{d.subject}</span> },
                { key: "contact_state", header: "Contact", render: (d) => <ContactBadge state={d.contact_state} /> },
                {
                  key: "sender_account_id",
                  header: "From",
                  hidden: true,
                  value: (d) => accountById.get(d.sender_account_id ?? -1)?.from_email || "",
                  render: (d) => (
                    <span className="text-xs">
                      {accountById.get(d.sender_account_id ?? -1)?.from_email || (
                        <span className="text-rose-600">not set</span>
                      )}
                    </span>
                  ),
                },
                { key: "status", header: "Status", render: (d) => <StatusBadge status={d.status} title={d.error || undefined} /> },
              ]}
            />
          </Card>
        </div>
      </div>

      <DraftEditor
        draftId={editorId}
        onClose={() => setEditorId(null)}
        onChanged={loadDrafts}
        onSendNow={(d) => {
          setEditorId(null);
          setDrafts((prev) => prev.map((x) => (x.id === d.id ? d : x)));
          setConfirmIds([d.id]);
        }}
        accounts={accounts}
        proposals={proposals}
        recipientTypes={recipientTypes}
      />

      <SendConfirmModal
        drafts={confirmIds === null ? null : confirmDrafts}
        accounts={accounts}
        dryRun={dryRun}
        onCancel={() => setConfirmIds(null)}
        onRemove={(id) => {
          setConfirmIds((ids) => (ids || []).filter((x) => x !== id));
          setSelectedReady((s) => {
            const n = new Set(s);
            n.delete(id);
            return n;
          });
        }}
        onConfirm={(ids) => {
          setConfirmIds(null);
          setSendStarted(true);
          sender.start(ids);
        }}
      />
    </>
  );
}
