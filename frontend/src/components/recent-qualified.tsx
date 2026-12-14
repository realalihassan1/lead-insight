"use client";

// Recent Qualified Leads: qualified leads that have not actually been emailed
// yet, across every search (not just the current run). It reads persisted
// data from /api/leads/recent-qualified, so it survives refreshes and logins.
//
// Discarding never deletes a lead: the backend sets lead_status = DISCARDED
// and keeps an audit row. The "Discarded" view lists them with a Restore
// action, which the backend refuses when the address is suppressed.

import { useCallback, useEffect, useMemo, useState } from "react";
import { DataTable } from "./DataTable";
import type { Column } from "./DataTable";
import { LeadDrawer } from "./leads";
import { useToast } from "./toast";
import { Alert, Badge, Button, Card, cx, Field, inputCls, Modal } from "./ui";
import { api, ApiError } from "@/lib/api";
import type { DraftStatus, Lead } from "@/lib/types";

// Fallback only: the canonical list comes from GET /api/leads/discard-reasons
// so the UI cannot drift from the backend.
const FALLBACK_REASONS = [
  "Irrelevant business",
  "Poor-quality contact",
  "Incorrect information",
  "Unsuitable outreach",
  "Other",
];

const DRAFT_LABEL: Record<DraftStatus, string> = {
  DRAFT: "Draft (incomplete)",
  AWAITING_REVIEW: "Needs attention",
  APPROVED: "Ready to send",
  SENDING: "Sending",
  SENT: "Sent",
  FAILED: "Failed",
  CANCELLED: "Cancelled",
};

function draftLabel(status: DraftStatus | null | undefined) {
  if (!status) return "No email yet";
  return DRAFT_LABEL[status] || status;
}

/**
 * Mirrors the backend rule in outreach.generate_drafts: a draft can only be
 * written for a lead with an address that is VALID or VERIFIED.
 */
function emailUsable(lead: Lead) {
  const status = String(lead.email_status || "").toUpperCase();
  return !!String(lead.email || "").trim() && (status === "VALID" || status === "VERIFIED");
}

function emailProblem(lead: Lead) {
  if (!String(lead.email || "").trim()) return "This lead has no email address yet.";
  return "This address is not verified, so an email cannot be written for it yet.";
}

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

export function RecentQualifiedLeads({
  onWriteEmail,
  refreshKey = 0,
}: {
  /** Open the existing campaign workflow for these leads. */
  onWriteEmail: (leads: Lead[]) => void;
  /** Bump to reload (e.g. after a search or a send). */
  refreshKey?: number;
}) {
  const toast = useToast();
  const [leads, setLeads] = useState<Lead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [detail, setDetail] = useState<Lead | null>(null);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Set<number>>(() => new Set());

  const [showDiscarded, setShowDiscarded] = useState(false);
  const [discarded, setDiscarded] = useState<Lead[]>([]);
  const [discardedLoading, setDiscardedLoading] = useState(false);
  const [discardedError, setDiscardedError] = useState<string | null>(null);
  const [restoringId, setRestoringId] = useState<number | null>(null);

  // One or many leads to discard. A single lead is just a one-item list, so
  // the individual and bulk flows share the same confirmation and API call.
  const [discardTargets, setDiscardTargets] = useState<Lead[]>([]);
  const [reasons, setReasons] = useState<string[]>(FALLBACK_REASONS);
  const [discardReason, setDiscardReason] = useState(FALLBACK_REASONS[0]);
  const [discardNote, setDiscardNote] = useState("");
  const [discarding, setDiscarding] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await api.recentQualified();
      setLeads(r.leads);
      // Drop selections for leads that are no longer in the list.
      const ids = new Set(r.leads.map((l) => l.id as number));
      setSelected((cur) => new Set([...cur].filter((id) => ids.has(id))));
      setError(null);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDiscarded = useCallback(async () => {
    setDiscardedLoading(true);
    try {
      const r = await api.discardedLeads();
      setDiscarded(r.leads);
      setDiscardedError(null);
    } catch (e) {
      setDiscardedError(errMsg(e));
    } finally {
      setDiscardedLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  useEffect(() => {
    let alive = true;
    api
      .discardReasons()
      .then((r) => {
        if (alive && r.reasons?.length) {
          setReasons(r.reasons);
          setDiscardReason((cur) => (r.reasons.includes(cur) ? cur : r.reasons[0]));
        }
      })
      .catch(() => {
        /* keep the fallback list */
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (showDiscarded) loadDiscarded();
  }, [showDiscarded, loadDiscarded, refreshKey]);

  // Search only affects what is shown and what "Select all" covers.
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return leads;
    return leads.filter((l) =>
      [l.business_name, l.email, l.website, l.lead_status, l.email_status]
        .map((v) => String(v || "").toLowerCase())
        .some((v) => v.includes(q)),
    );
  }, [leads, query]);

  const selectedLeads = useMemo(
    () => leads.filter((l) => selected.has(l.id as number)),
    [leads, selected],
  );
  const allSelected = filtered.length > 0 && filtered.every((l) => selected.has(l.id as number));

  const toggleAll = () => {
    const ids = filtered.map((l) => l.id as number);
    setSelected((cur) => {
      const next = new Set(cur);
      if (allSelected) ids.forEach((id) => next.delete(id));
      else ids.forEach((id) => next.add(id));
      return next;
    });
  };

  const toggleOne = (id: number) => {
    setSelected((cur) => {
      const next = new Set(cur);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const openDiscard = (lead: Lead) => {
    setDiscardTargets([lead]);
    setDiscardReason(reasons[0]);
    setDiscardNote("");
  };

  const openBulkDiscard = () => {
    if (!selectedLeads.length) return;
    setDiscardTargets(selectedLeads);
    setDiscardReason(reasons[0]);
    setDiscardNote("");
  };

  const confirmDiscard = async () => {
    const targets = discardTargets.filter((l) => l.id != null);
    if (!targets.length) return;
    setDiscarding(true);
    const failed: string[] = [];
    try {
      for (const lead of targets) {
        try {
          await api.discardLead(lead.id as number, {
            reason: discardReason,
            note: discardNote.trim(),
          });
        } catch (e) {
          failed.push(`${lead.business_name || `Lead ${lead.id}`}: ${errMsg(e)}`);
        }
      }
      const done = targets.length - failed.length;
      if (done > 0) {
        toast.success(
          done === 1
            ? `${targets[0].business_name || "Lead"} was discarded. It is kept in the Discarded list and can be restored.`
            : `${done} leads were discarded. They are kept in the Discarded list and can be restored.`,
          done === 1 ? "Lead discarded" : "Leads discarded",
        );
      }
      if (failed.length) {
        toast.error(failed.join(" · "), "Some leads could not be discarded");
      }
      setDiscardTargets([]);
      setSelected(new Set());
      await load();
      if (showDiscarded) await loadDiscarded();
    } finally {
      setDiscarding(false);
    }
  };

  const restore = async (lead: Lead) => {
    if (!lead.id) return;
    setRestoringId(lead.id);
    try {
      await api.restoreLead(lead.id);
      toast.success(`${lead.business_name || "Lead"} was restored.`, "Lead restored");
      await loadDiscarded();
      await load();
    } catch (e) {
      toast.error(errMsg(e), "Could not restore the lead");
    } finally {
      setRestoringId(null);
    }
  };

  const discardedColumns = useMemo<Column<Lead>[]>(
    () => [
      {
        key: "business_name",
        header: "Company",
        render: (l) => <span className="font-medium text-slate-900">{l.business_name || "—"}</span>,
      },
      {
        key: "email",
        header: "Email",
        render: (l) => (l.email ? <span className="break-all">{l.email}</span> : <span className="text-slate-400">—</span>),
      },
      {
        key: "discard_reason_log",
        header: "Reason",
        render: (l) => (
          <span title={l.discard_note || undefined}>{l.discard_reason_log || l.discard_reason || "—"}</span>
        ),
        value: (l) => l.discard_reason_log || l.discard_reason || "",
      },
      {
        key: "previous_status",
        header: "Was",
        render: (l) => <Badge value={l.previous_status} />,
        value: (l) => l.previous_status || "",
      },
      {
        key: "actions",
        header: "Actions",
        render: (l) => (
          <div className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
            <Button variant="ghost" onClick={() => setDetail(l)}>
              Review
            </Button>
            <Button
              variant="secondary"
              loading={restoringId === l.id}
              onClick={() => restore(l)}
              data-testid={`restore-lead-${l.id}`}
            >
              Restore
            </Button>
          </div>
        ),
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [restoringId],
  );

  const bulkCount = selectedLeads.length;
  const discardCount = discardTargets.length;

  return (
    <>
      <Card
        title="Recent Qualified Leads"
        description="Qualified leads that have not been emailed yet, from every search. Sorted by most recently qualified."
        actions={
          <div className="flex items-center gap-2">
            <Badge value={`${leads.length} READY`} />
            <Button
              variant="ghost"
              onClick={() => setShowDiscarded((v) => !v)}
              data-testid="toggle-discarded"
            >
              {showDiscarded ? "Hide discarded" : "Discarded"}
            </Button>
          </div>
        }
      >
        {error && (
          <div className="mb-3">
            <Alert tone="error">{error}</Alert>
          </div>
        )}

        {/* Selection + bulk actions */}
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
            <input
              type="checkbox"
              aria-label="Select all recent qualified leads"
              checked={allSelected}
              onChange={toggleAll}
              disabled={!filtered.length}
              data-testid="select-all-recent"
            />
            Select all
          </label>
          {bulkCount > 0 && (
            <span className="text-xs font-medium text-brand-700">{bulkCount} selected</span>
          )}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              disabled={!bulkCount}
              onClick={() => onWriteEmail(selectedLeads)}
              data-testid="bulk-write-email"
            >
              Write Email{bulkCount ? ` (${bulkCount})` : ""}
            </Button>
            <Button
              variant="danger"
              disabled={!bulkCount}
              onClick={openBulkDiscard}
              data-testid="bulk-discard"
            >
              Discard Selected{bulkCount ? ` (${bulkCount})` : ""}
            </Button>
          </div>
        </div>

        <input
          className={cx(inputCls, "mb-2 max-w-xs")}
          placeholder="Search recent qualified leads…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label="Search recent qualified leads"
        />

        {/* Compact list rows */}
        <div
          data-testid="recent-qualified"
          className="overflow-hidden rounded-xl border border-slate-200/80"
        >
          {loading && leads.length === 0 ? (
            <p className="px-3 py-6 text-center text-sm text-slate-500">Loading…</p>
          ) : filtered.length === 0 ? (
            <p className="px-3 py-6 text-center text-sm text-slate-500">
              {query
                ? "No leads match your search."
                : "No qualified leads are waiting for an email. Run a search above, or check the Discarded list."}
            </p>
          ) : (
            <ul className="divide-y divide-slate-100 bg-white">
              {filtered.map((l) => {
                const id = l.id as number;
                const usable = emailUsable(l);
                return (
                  <li
                    key={id}
                    className={cx(
                      "flex items-center gap-2 px-2 py-1.5 text-sm",
                      selected.has(id) ? "bg-emerald-50/60" : "hover:bg-brand-50/40",
                    )}
                  >
                    <input
                      type="checkbox"
                      aria-label={`Select ${l.business_name || "lead"}`}
                      checked={selected.has(id)}
                      onChange={() => toggleOne(id)}
                      data-testid={`select-lead-${id}`}
                    />
                    <button
                      type="button"
                      onClick={() => setDetail(l)}
                      className="flex min-w-0 flex-1 items-center gap-2 text-left"
                      title={l.business_name || undefined}
                    >
                      <span className="truncate font-medium text-slate-900">
                        {l.business_name || "—"}
                      </span>
                      <span
                        className={cx(
                          "hidden truncate text-xs sm:inline",
                          usable ? "text-slate-500" : "text-rose-600",
                        )}
                        title={usable ? l.email || undefined : emailProblem(l)}
                      >
                        {usable ? l.email : l.email ? "Unverified email" : "No email"}
                      </span>
                    </button>
                    <Badge value={l.lead_status} />
                    <Badge
                      value={draftLabel(l.draft_status)}
                      title={l.draft_id ? `Draft #${l.draft_id}` : "No email written yet"}
                    />
                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        onClick={() => setDetail(l)}
                        className="rounded px-1.5 py-0.5 text-xs font-medium text-slate-600 hover:bg-slate-100"
                        data-testid={`review-lead-${id}`}
                      >
                        Review
                      </button>
                      <button
                        type="button"
                        onClick={() => onWriteEmail([l])}
                        disabled={!usable}
                        title={usable ? undefined : emailProblem(l)}
                        className="rounded px-1.5 py-0.5 text-xs font-medium text-brand-700 hover:bg-brand-50 disabled:cursor-not-allowed disabled:text-slate-400 disabled:hover:bg-transparent"
                        data-testid={`write-email-${id}`}
                      >
                        {l.draft_id ? "Continue" : "Write"}
                      </button>
                      <button
                        type="button"
                        onClick={() => openDiscard(l)}
                        className="rounded px-1.5 py-0.5 text-xs font-medium text-rose-600 hover:bg-rose-50"
                        data-testid={`discard-lead-${id}`}
                      >
                        Discard
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        {showDiscarded && (
          <div className="mt-6 border-t border-slate-200 pt-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-sm font-semibold text-brand-900">Discarded leads</h4>
                <p className="text-xs text-slate-500">
                  Kept for review, not deleted. Restore a lead to put it back in the qualified list.
                </p>
              </div>
              <Badge value={`${discarded.length} DISCARDED`} />
            </div>
            {discardedError && (
              <div className="mb-3">
                <Alert tone="error">{discardedError}</Alert>
              </div>
            )}
            <DataTable
              testId="discarded-leads"
              columns={discardedColumns}
              rows={discarded}
              rowKey={(l, i) => `${l.id ?? l.business_name}-${i}`}
              loading={discardedLoading}
              onRowClick={setDetail}
              searchable
              searchPlaceholder="Search discarded leads…"
              emptyMessage="No discarded leads."
            />
          </div>
        )}
      </Card>

      <Modal
        open={discardCount > 0}
        title={discardCount === 1 ? "Discard this lead?" : `Discard ${discardCount} leads?`}
        onClose={() => (discarding ? undefined : setDiscardTargets([]))}
        footer={
          <>
            <Button variant="ghost" onClick={() => setDiscardTargets([])} disabled={discarding}>
              Cancel
            </Button>
            <Button variant="danger" loading={discarding} onClick={confirmDiscard} data-testid="confirm-discard">
              {discardCount === 1 ? "Discard lead" : `Discard ${discardCount} leads`}
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <p>
            {discardCount === 1 ? (
              <>
                <strong>{discardTargets[0]?.business_name || "This lead"}</strong> will be removed from the qualified
                and campaign-ready lists and cannot be emailed.
              </>
            ) : (
              <>
                <strong>{discardCount} leads</strong> will be removed from the qualified and campaign-ready lists and
                cannot be emailed.
              </>
            )}{" "}
            They are not deleted — you can restore them later from the Discarded list.
          </p>

          {discardCount > 1 && (
            <ul className="max-h-40 overflow-auto rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
              {discardTargets.map((l) => (
                <li key={l.id} className="truncate">
                  {l.business_name || `Lead ${l.id}`}
                </li>
              ))}
            </ul>
          )}

          <Field label="Reason" htmlFor="discard-reason">
            <select
              id="discard-reason"
              className={inputCls}
              value={discardReason}
              onChange={(e) => setDiscardReason(e.target.value)}
              data-testid="discard-reason"
            >
              {reasons.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </Field>

          <Field label="Note (optional)" htmlFor="discard-note">
            <textarea
              id="discard-note"
              className={inputCls}
              rows={3}
              value={discardNote}
              onChange={(e) => setDiscardNote(e.target.value)}
              placeholder="Anything worth remembering about this decision."
              data-testid="discard-note"
            />
          </Field>
        </div>
      </Modal>

      <LeadDrawer lead={detail} onClose={() => setDetail(null)} />
    </>
  );
}
