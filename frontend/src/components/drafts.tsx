"use client";

import { useCallback, useEffect, useState } from "react";
import { DataTable } from "./DataTable";
import { Alert, Badge, Button, Card, cx, Field, inputCls, Metric, Modal } from "./ui";
import { useToast } from "./toast";
import { useAppState, useJob } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { DraftPatch } from "@/lib/api";
import { formatDate, websiteHref } from "@/lib/format";
import type { Draft, DraftPreview, DraftSendResult, DraftSendRow, DraftStatus, Proposal, RecipientType, SenderAccount } from "@/lib/types";

export const FIT_LABELS: Record<string, string> = {
  customer: "Likely customer",
  partner: "Possible partner",
  competitor: "Possible competitor",
  uncertain: "Fit uncertain",
};

/** Plain-language names for draft states (the API keeps the original codes). */
export const STATUS_LABELS: Record<DraftStatus, string> = {
  DRAFT: "Needs attention",
  AWAITING_REVIEW: "Needs attention",
  APPROVED: "Ready to send",
  SENDING: "Sending",
  SENT: "Sent",
  FAILED: "Failed",
  CANCELLED: "Cancelled",
};

export const TONES = [
  { key: "", label: "Default tone" },
  { key: "professional", label: "Professional" },
  { key: "friendly", label: "Friendly" },
  { key: "concise", label: "Short & concise" },
  { key: "formal", label: "Formal" },
];

const SOURCE_LABELS: Record<string, string> = {
  user: "chosen by you",
  rule: "from the email address / job title",
  ai: "suggested by AI",
  default: "default, not confirmed",
};

const DECISION_LABELS: Record<string, string> = {
  relevant: "Relevant",
  not_relevant: "Not relevant",
  insufficient_information: "Insufficient information",
};

export function StatusBadge({ status, title }: { status: DraftStatus; title?: string }) {
  return <Badge value={STATUS_LABELS[status] || status} title={title} />;
}

export function ContactBadge({ state }: { state?: string }) {
  return <Badge value={state === "previously_contacted" ? "PREVIOUSLY CONTACTED" : "NEW CONTACT"} />;
}

export function FitBadge({ fit }: { fit?: string | null }) {
  if (!fit) return <span className="text-slate-400">—</span>;
  return <Badge value={fit} title={FIT_LABELS[fit]} />;
}

export function DecisionBadge({ decision }: { decision?: string | null }) {
  if (!decision) return <span className="text-slate-400">—</span>;
  return <Badge value={DECISION_LABELS[decision] || decision} />;
}

export function accountLabel(a: SenderAccount) {
  return `${a.label}${a.from_email && a.label !== a.from_email ? ` (${a.from_email})` : ""}`;
}

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

type Tab = "edit" | "preview" | "original";
type Part = "all" | "subject" | "body";

/**
 * Review one draft: see who it goes to and why, edit subject/body,
 * regenerate all of it or only the subject/body, preview the final
 * message, mark it ready, send it, or cancel it. Edits only affect this
 * draft and are kept until you regenerate or undo them.
 */
export function DraftEditor({
  draftId,
  onClose,
  onChanged,
  onSendNow,
  accounts,
  proposals,
  recipientTypes,
  showSendNow = true,
}: {
  draftId: number | null;
  onClose: () => void;
  onChanged: () => void;
  onSendNow: (draft: Draft) => void;
  accounts: SenderAccount[];
  proposals: Proposal[];
  recipientTypes: RecipientType[];
  showSendNow?: boolean;
}) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [tab, setTab] = useState<Tab>("edit");
  const [preview, setPreview] = useState<DraftPreview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [instructions, setInstructions] = useState("");
  const [tone, setTone] = useState("");
  const [confirmDiscard, setConfirmDiscard] = useState<null | (() => void)>(null);

  const load = useCallback(async (id: number) => {
    try {
      const d = await api.draft(id);
      setDraft(d);
      setSubject(d.subject);
      setBody(d.body);
      setInstructions(d.context?.instructions || "");
      setTone(d.context?.tone || "");
      setError(null);
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    setDraft(null);
    setPreview(null);
    setTab("edit");
    setNotice(null);
    setError(null);
    setInstructions("");
    setTone("");
    if (draftId != null) load(draftId);
  }, [draftId, load]);

  const dirty = !!draft && (subject !== draft.subject || body !== draft.body);
  const editable = !!draft && ["DRAFT", "AWAITING_REVIEW", "APPROVED"].includes(draft.status);
  const kind = draft?.context?.kind || "bulk";

  const run = async (label: string, fn: () => Promise<Draft | void>, okMsg?: string) => {
    setBusy(label);
    setError(null);
    setNotice(null);
    try {
      const d = await fn();
      if (d) {
        setDraft(d);
        setSubject(d.subject);
        setBody(d.body);
      }
      if (okMsg) setNotice(okMsg);
      onChanged();
      return true;
    } catch (e) {
      setError(errMsg(e));
      return false;
    } finally {
      setBusy(null);
    }
  };

  const save = () => run("save", () => api.updateDraft(draft!.id, { subject, body }), "Changes saved.");
  const patchField = (p: DraftPatch, msg: string) => run("patch", () => api.updateDraft(draft!.id, p), msg);

  // Actions that replace the text ask first when there are unsaved edits.
  // Regenerating only the subject keeps the body you see (saved first).
  const guard = (fn: () => void) => (dirty ? setConfirmDiscard(() => fn) : fn());

  const regenerate = (part: Part, alternative = false) => {
    const go = () =>
      run(
        alternative ? "alt" : `regen-${part}`,
        async () => {
          if (part === "subject" && body !== draft!.body) await api.updateDraft(draft!.id, { body });
          if (part === "body" && subject !== draft!.subject) await api.updateDraft(draft!.id, { subject });
          return api.regenerateDraft(draft!.id, { alternative, instructions, part, tone });
        },
        alternative
          ? "A different version was written."
          : part === "subject"
            ? "New subject written; your body text was kept."
            : part === "body"
              ? "New body written; your subject was kept."
              : "Email rewritten.",
      );
    // Only the part being replaced can lose edits.
    const losesEdits =
      part === "all" ? dirty : part === "subject" ? subject !== draft!.subject : body !== draft!.body;
    return losesEdits ? setConfirmDiscard(() => go) : go();
  };

  const approve = async () => {
    if (dirty && !(await run("save", () => api.updateDraft(draft!.id, { subject, body })))) return;
    await run("approve", () => api.approveDraft(draft!.id), "Marked ready to send.");
  };

  const sendNow = async () => {
    if (dirty && !(await run("save", () => api.updateDraft(draft!.id, { subject, body })))) return;
    let d = draft!;
    if (d.status !== "APPROVED") {
      setBusy("approve");
      try {
        d = await api.approveDraft(d.id);
        setDraft(d);
        onChanged();
      } catch (e) {
        setError(errMsg(e));
        setBusy(null);
        return;
      }
      setBusy(null);
    }
    onSendNow(d);
  };

  const openPreview = async () => {
    setTab("preview");
    if (dirty) {
      setPreview(null);
      return;
    }
    try {
      setPreview(await api.previewDraft(draft!.id));
    } catch (e) {
      setError(errMsg(e));
    }
  };

  const ctx = draft?.context || {};
  const history = ctx.contact_history;
  const account = accounts.find((a) => a.id === draft?.sender_account_id);
  const site = ctx.website;
  const websiteEvidence = site?.research?.evidence || site?.evidence || [];
  const siteSuitability = site?.prospect_assessment?.prospect_suitability;
  const siteDecision = site?.decision || (siteSuitability === "suitable" ? "relevant" : siteSuitability === "not_suitable" ? "not_relevant" : "insufficient_information");
  const siteOverride = site?.manual_override || site?.override;
  const manual = ctx.manual;

  return (
    <Modal
      open={draftId != null}
      size="xl"
      title={draft ? `Review email to ${draft.business_name || draft.recipient_email}` : "Review email"}
      onClose={onClose}
      footer={
        draft && (
          <div className="flex w-full flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-2">
              {editable && (
                <Button variant="ghost" onClick={() => { if (window.confirm(`Discard the email to ${draft.recipient_email}? It will not be sent. You can reopen it later.`)) void run("cancel", () => api.cancelDraft(draft.id), "Email discarded and removed from the pending queue."); }} loading={busy === "cancel"} disabled={!!busy}>
                  Discard email
                </Button>
              )}
              {(draft.status === "FAILED" || draft.status === "CANCELLED") && (
                <Button variant="secondary" onClick={() => run("reopen", () => api.reopenDraft(draft.id), "Reopened.")} loading={busy === "reopen"}>
                  Reopen
                </Button>
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" onClick={onClose}>
                Close
              </Button>
              {editable && (
                <Button variant="secondary" onClick={save} disabled={!dirty} loading={busy === "save"}>
                  Save changes
                </Button>
              )}
              {editable && draft.status !== "APPROVED" && (
                <Button variant="success" onClick={approve} loading={busy === "approve"} data-testid="approve-draft">
                  Mark ready to send
                </Button>
              )}
              {editable && showSendNow && (
                <Button variant="danger" onClick={sendNow} loading={busy === "approve"}>
                  Send…
                </Button>
              )}
            </div>
          </div>
        )
      }
    >
      {!draft && !error && <p className="text-slate-500">Loading…</p>}
      {error && (
        <div className="mb-3">
          <Alert tone="error" onClose={() => setError(null)}>
            {error}
          </Alert>
        </div>
      )}
      {draft && kind === "manual" && (
        <div className="mb-4">
          <Alert tone="info" title="General introductory email">
            Not website-analyzed and not AI-qualified. The AI only knows the details you typed, so the email must not claim to know the recipient’s
            business or needs.
          </Alert>
        </div>
      )}
      {draft && kind === "website" && site && (
        <div className="mb-4">
          <Alert tone="info" title="Website-based email">
            Written from facts found on {draft.website ? draft.website.replace(/^https?:\/\//, "").replace(/\/$/, "") : "the company’s website"}. AI
            Prompt 3 suitability: <DecisionBadge decision={siteDecision} />
            {siteOverride && (
              <>
                {" "}
                · overridden by a team member to <DecisionBadge decision={siteOverride.decision} /> (“{siteOverride.note}”)
              </>
            )}
          </Alert>
        </div>
      )}
      {draft && (
        <div className="grid gap-5 lg:grid-cols-[320px_1fr]">
          {/* ---------- Who / why ---------- */}
          <aside className="space-y-4 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={draft.status} />
              <span className="text-xs text-slate-500">
                Version {draft.variant} · {draft.source === "ai" ? "AI written" : "Proposal/template text"}
                {draft.edited ? " · edited by you" : ""}
                {ctx.auto_approved && draft.status === "APPROVED" ? " · passed all checks" : ""}
              </span>
            </div>

            <section className="space-y-1">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">To</p>
              {(ctx.contact_name || draft.recipient_name !== "there") && (
                <p className="font-medium text-slate-900">{ctx.contact_name || draft.recipient_name}</p>
              )}
              <p className="break-all text-slate-700">{draft.recipient_email}</p>
              {ctx.job_title && <p className="text-slate-500">{ctx.job_title}</p>}
              <div className="pt-1">
                <ContactBadge state={history?.state} />
                {history?.state === "previously_contacted" && (
                  <p className="mt-1 text-xs text-amber-700">
                    Emailed {history.sent_count}× before, last on {formatDate(history.last_sent_at)}.
                  </p>
                )}
              </div>
              {history?.state === "previously_contacted" && editable && (
                <label className="mt-2 flex items-center gap-2 text-xs text-slate-700">
                  <input type="checkbox" checked={!!draft.allow_repeat} onChange={(e) => patchField({ allow_repeat: e.target.checked }, "Saved.")} />
                  Allow follow-up to this address
                </label>
              )}
            </section>

            {kind === "manual" ? (
              <section className="space-y-1">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">What you told the AI</p>
                {manual && [manual.name, manual.company, manual.industry, manual.notes].some(Boolean) ? (
                  <dl className="space-y-0.5 text-xs text-slate-600">
                    {manual.name && <div>Name: {manual.name}</div>}
                    {manual.company && <div>Company: {manual.company}</div>}
                    {manual.industry && <div>Industry: {manual.industry}</div>}
                    {manual.notes && <div>Notes: {manual.notes}</div>}
                  </dl>
                ) : (
                  <p className="text-xs text-slate-500">Only the email address.</p>
                )}
              </section>
            ) : (
              <section className="space-y-1">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Company</p>
                <p className="font-medium text-slate-900">{draft.business_name}</p>
                {draft.website && (
                  <a href={websiteHref(draft.website)} target="_blank" rel="noreferrer" className="break-all text-brand-700 hover:underline">
                    {draft.website.replace(/^https?:\/\//, "").replace(/\/$/, "")}
                  </a>
                )}
                <p className="text-slate-500">{[ctx.industry, [ctx.city, ctx.state].filter(Boolean).join(", ")].filter(Boolean).join(" · ")}</p>
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <FitBadge fit={ctx.prospect_fit} />
                  {ctx.lead_score != null && <span className="text-xs text-slate-500">Lead score {ctx.lead_score}</span>}
                </div>
                {ctx.fit_reason && <p className="text-xs text-slate-500">{ctx.fit_reason}</p>}
              </section>
            )}

            {kind === "website" && !!websiteEvidence.length && (
              <details className="text-xs text-slate-600" open>
                <summary className="cursor-pointer font-medium text-slate-700">Evidence from the website</summary>
                <ul className="mt-1 space-y-1">
                  {websiteEvidence.map((e, i) => (
                    <li key={i} className="border-l-2 border-brand-200 pl-2 italic">
                      “{e.finding || e.quote}”{e.source === "team notes" && <span className="not-italic text-slate-400"> (team notes)</span>}
                    </li>
                  ))}
                </ul>
              </details>
            )}

            {kind === "bulk" && (
              <Field
                label="Recipient type"
                htmlFor="d-rtype"
                hint={
                  ctx.recipient_type_source
                    ? `${SOURCE_LABELS[ctx.recipient_type_source] || ctx.recipient_type_source}${ctx.recipient_type_evidence ? ` — ${ctx.recipient_type_evidence}` : ""}`
                    : undefined
                }
              >
                <select
                  id="d-rtype"
                  className={inputCls}
                  value={draft.recipient_type}
                  disabled={!editable}
                  onChange={(e) => patchField({ recipient_type: e.target.value as Draft["recipient_type"] }, "Recipient type saved. Regenerate to adapt the wording.")}
                >
                  {recipientTypes.map((t) => (
                    <option key={t.key} value={t.key}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </Field>
            )}

            <Field label={kind === "manual" ? "Service focus" : "Service / proposal"} htmlFor="d-proposal" hint="Changing it doesn’t rewrite the text until you regenerate.">
              <select
                id="d-proposal"
                className={inputCls}
                value={draft.proposal_id || ""}
                disabled={!editable}
                onChange={(e) => patchField({ proposal_id: e.target.value }, "Service saved. Click Regenerate to use it in the text.")}
              >
                <option value="">{kind === "manual" ? "General introduction (no specific service)" : "No specific proposal"}</option>
                {proposals.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.id}. {p.category}
                  </option>
                ))}
              </select>
            </Field>
            {kind === "bulk" && !!ctx.proposal_lines?.length && (
              <details className="text-xs text-slate-600">
                <summary className="cursor-pointer font-medium text-slate-700">Proposal points used</summary>
                <ul className="mt-1 list-disc space-y-1 pl-4">
                  {ctx.proposal_lines.map((l, i) => (
                    <li key={i}>{l}</li>
                  ))}
                </ul>
              </details>
            )}

            <Field
              label="Send from"
              htmlFor="d-account"
              hint={account ? account.blocked_reason || `${account.remaining_today} of ${account.effective_daily_limit} left today` : "Choose which account sends this email."}
            >
              <select
                id="d-account"
                className={inputCls}
                value={draft.sender_account_id ?? ""}
                disabled={!editable}
                onChange={(e) => patchField({ sender_account_id: e.target.value ? Number(e.target.value) : null }, "Sending account saved.")}
              >
                <option value="">— choose —</option>
                {accounts.map((a) => (
                  <option key={a.id} value={a.id} disabled={!a.is_active}>
                    {accountLabel(a)}
                    {!a.is_active ? " (off)" : ""}
                  </option>
                ))}
              </select>
            </Field>

            {kind === "bulk" && ctx.ai_notes && Object.keys(ctx.ai_notes).length > 0 && (
              <details className="text-xs text-slate-600">
                <summary className="cursor-pointer font-medium text-slate-700">AI qualification notes</summary>
                <dl className="mt-1 space-y-1">
                  {Object.entries(ctx.ai_notes).map(([k, v]) => (
                    <div key={k}>
                      <dt className="font-medium">{k.replace(/_/g, " ")}</dt>
                      <dd>{String(v)}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            )}
          </aside>

          {/* ---------- The email ---------- */}
          <div className="min-w-0 space-y-3">
            {!!draft.problems?.length && (
              <Alert tone="error" title="Can’t be sent yet">
                <ul className="list-disc pl-4">
                  {draft.problems.map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
              </Alert>
            )}
            {!!draft.warnings?.length && (
              <Alert tone="warning" title="Check before sending">
                <ul className="list-disc pl-4">
                  {draft.warnings.map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
              </Alert>
            )}
            {draft.error && draft.status !== "SENT" && <Alert tone={draft.status === "FAILED" ? "error" : "warning"}>{draft.error}</Alert>}
            {notice && (
              <Alert tone="success" onClose={() => setNotice(null)}>
                {notice}
              </Alert>
            )}
            {confirmDiscard && (
              <Alert tone="warning" title="Replace your unsaved edits?">
                <div className="mt-2 flex gap-2">
                  <Button
                    variant="danger"
                    onClick={() => {
                      const fn = confirmDiscard;
                      setConfirmDiscard(null);
                      fn();
                    }}
                  >
                    Yes, replace them
                  </Button>
                  <Button variant="secondary" onClick={() => setConfirmDiscard(null)}>
                    Keep my edits
                  </Button>
                </div>
              </Alert>
            )}

            <div className="flex gap-1 border-b border-slate-200" role="tablist">
              {(
                [
                  ["edit", "Edit"],
                  ["preview", "Preview final email"],
                  ["original", "AI’s version"],
                ] as [Tab, string][]
              ).map(([k, label]) => (
                <button
                  key={k}
                  role="tab"
                  aria-selected={tab === k}
                  onClick={() => (k === "preview" ? openPreview() : setTab(k))}
                  className={cx(
                    "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
                    tab === k ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-700",
                  )}
                >
                  {label}
                </button>
              ))}
            </div>

            {tab === "edit" && (
              <div className="space-y-3">
                <Field label="Subject" htmlFor="d-subject">
                  <input id="d-subject" className={inputCls} value={subject} maxLength={300} disabled={!editable} onChange={(e) => setSubject(e.target.value)} />
                </Field>
                <Field label="Email body" htmlFor="d-body" hint="The signature is included; the opt-out footer is added when sending (see Preview).">
                  <textarea id="d-body" rows={14} className={cx(inputCls, "font-sans leading-relaxed")} value={body} disabled={!editable} onChange={(e) => setBody(e.target.value)} />
                </Field>
                {dirty && <p className="text-xs text-amber-700">Unsaved changes — they are kept until you save, regenerate or undo them.</p>}

                {editable && (
                  <div className="space-y-3 rounded-lg bg-slate-50 p-3">
                    <p className="text-sm font-medium text-brand-900">Ask the AI to rewrite</p>
                    <div className="grid gap-3 sm:grid-cols-[180px_1fr]">
                      <Field label="Tone" htmlFor="d-tone">
                        <select id="d-tone" className={inputCls} value={tone} onChange={(e) => setTone(e.target.value)}>
                          {TONES.map((t) => (
                            <option key={t.key} value={t.key}>
                              {t.label}
                            </option>
                          ))}
                        </select>
                      </Field>
                      <Field label="Instructions (optional)" htmlFor="d-instr" hint='e.g. "Shorter", "Mention permit drawings", "Focus on overflow capacity".'>
                        <input id="d-instr" className={inputCls} value={instructions} maxLength={1000} onChange={(e) => setInstructions(e.target.value)} />
                      </Field>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Button variant="secondary" onClick={() => regenerate("all")} loading={busy === "regen-all"} disabled={!!busy}>
                        ↻ Rewrite whole email
                      </Button>
                      <Button variant="secondary" onClick={() => regenerate("subject")} loading={busy === "regen-subject"} disabled={!!busy}>
                        Subject only
                      </Button>
                      <Button variant="secondary" onClick={() => regenerate("body")} loading={busy === "regen-body"} disabled={!!busy}>
                        Body only
                      </Button>
                      <Button variant="secondary" onClick={() => regenerate("all", true)} loading={busy === "alt"} disabled={!!busy}>
                        ⇄ Different version
                      </Button>
                      {(draft.edited === 1 || dirty) && (
                        <Button variant="ghost" onClick={() => guard(() => run("revert", () => api.revertDraft(draft.id), "Back to the AI’s version."))} disabled={!!busy}>
                          Undo my edits
                        </Button>
                      )}
                    </div>
                    <p className="text-xs text-slate-500">The service, recipient and verified facts stay the same when rewriting. Nothing is rewritten unless you click.</p>
                  </div>
                )}
              </div>
            )}

            {tab === "preview" &&
              (dirty ? (
                <Alert tone="info">Save your changes to preview the final email.</Alert>
              ) : !preview ? (
                <p className="text-slate-500">Loading preview…</p>
              ) : (
                <EmailPreview preview={preview} />
              ))}

            {tab === "original" && (
              <div className="rounded-lg border border-slate-200">
                <p className="border-b border-slate-100 bg-slate-50 px-4 py-2 text-xs text-slate-500">
                  As written by the AI (version {draft.variant}). Your edits never change this or the proposal library.
                </p>
                <p className="px-4 pt-3 text-sm font-medium">{draft.generated_subject}</p>
                <pre className="max-h-[50vh] overflow-auto whitespace-pre-wrap px-4 py-3 font-sans text-sm">{draft.generated_body}</pre>
              </div>
            )}

            {draft.status === "SENT" && (
              <p className="text-xs text-slate-500">
                Sent {formatDate(draft.sent_at)} · campaign {draft.campaign_id} · Message-ID {draft.message_id}
              </p>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}

export function EmailPreview({ preview }: { preview: DraftPreview }) {
  return (
    <div className="rounded-lg border border-slate-200">
      <dl className="grid grid-cols-[80px_1fr] gap-y-1 border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs">
        <dt className="text-slate-500">From</dt>
        <dd className="break-all">{preview.from}</dd>
        <dt className="text-slate-500">To</dt>
        <dd className="break-all">{preview.to}</dd>
        <dt className="text-slate-500">Subject</dt>
        <dd className="font-medium">{preview.subject}</dd>
      </dl>
      <pre className="max-h-[50vh] overflow-auto whitespace-pre-wrap px-4 py-3 font-sans text-sm">{preview.body}</pre>
    </div>
  );
}

/**
 * The human approval step before anything is sent: lists every recipient
 * with subject, sending account and (expandable) full email, lets you
 * remove any of them, and needs an explicit click.
 */
export function SendConfirmModal({
  drafts,
  accounts,
  dryRun,
  onCancel,
  onRemove,
  onConfirm,
}: {
  drafts: Draft[] | null;
  accounts: SenderAccount[];
  dryRun: boolean;
  onCancel: () => void;
  onRemove: (id: number) => void;
  onConfirm: (ids: number[]) => void;
}) {
  const byId = new Map(accounts.map((a) => [a.id, a]));
  const list = drafts || [];
  return (
    <Modal
      open={drafts !== null}
      size={list.length === 1 ? "xl" : "md"}
      title={dryRun ? "Dry run these emails?" : `Send ${list.length} real email${list.length === 1 ? "" : "s"}?`}
      onClose={onCancel}
      footer={
        <>
          <Button variant="secondary" onClick={onCancel}>
            Cancel
          </Button>
          <Button variant={dryRun ? "primary" : "danger"} data-testid="confirm-live-send" disabled={list.length === 0} onClick={() => onConfirm(list.map((d) => d.id))}>
            {dryRun ? "Dry run" : "Send"} {list.length} email{list.length === 1 ? "" : "s"}
          </Button>
        </>
      }
    >
      <p>
        {dryRun ? (
          <>
            Dry Run is <strong>on</strong>: nothing will be sent. The emails are only logged.
          </>
        ) : (
          <>
            Dry Run is <strong>off</strong>. These emails will be sent for real. Check each recipient, subject, sending account and text:
          </>
        )}
      </p>
      <ul className="mt-2 max-h-[60vh] divide-y divide-slate-100 overflow-auto rounded-lg border border-slate-200" data-testid="confirm-send-list">
        {list.map((d) => (
          <li key={d.id} className="px-3 py-2">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0 break-words">
                <p>
                  <span className="font-medium">{d.business_name || d.recipient_email}</span> — <span className="text-slate-500">{d.recipient_email}</span>
                </p>
                <p className="text-xs text-slate-500">
                  “{d.subject}” · from {byId.get(d.sender_account_id ?? -1)?.from_email || "?"}
                </p>
              </div>
              <Button variant="secondary" className="shrink-0" onClick={() => onRemove(d.id)} aria-label={`Don't send to ${d.recipient_email}`}>
                Remove
              </Button>
            </div>
            <details className="mt-1" open={list.length === 1}>
              <summary className="cursor-pointer text-xs font-medium text-brand-700">Show email</summary>
              <pre className="mt-1 max-h-72 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-2 font-sans text-xs">{d.body}</pre>
            </details>
          </li>
        ))}
      </ul>
      {list.length === 0 && <p className="mt-2 text-amber-700">All emails removed. Nothing will be sent.</p>}
    </Modal>
  );
}

/** Starts a send job (dry run or live) and follows it; shared by every page that sends. */
export function useDraftSender(onDone?: () => void) {
  const { dryRun, jobIds, setJobId, refreshStats, bumpData } = useAppState();
  const toast = useToast();
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const job = useJob<DraftSendResult>(
    jobIds.send,
    (j) => {
      refreshStats();
      bumpData();
      onDone?.();
      const r = j.result;
      if (r) {
        const s = r.summary;
        if (s.queued != null) {
          toast.info(`${s.queued} email job${s.queued === 1 ? "" : "s"} added to the campaign queue.`, "Added to queue");
          return;
        }
        const detail = r.dry_run
          ? `${s.dry_run} would be sent · ${s.failed} failed · ${s.skipped} skipped.`
          : `${s.sent} sent · ${s.failed} failed · ${s.skipped} skipped.`;
        if (r.dry_run) toast.info(detail, "Dry run complete");
        else if (s.failed > 0) toast.warning(detail, "Send finished with failures");
        else toast.success(detail, "Send complete");
      }
    },
    () => setJobId("send", undefined),
  );

  const start = async (ids: number[]) => {
    setError(null);
    setStarting(true);
    try {
      const j = await api.sendDrafts({ draft_ids: ids, dry_run: dryRun, confirm_live_send: !dryRun });
      setJobId("send", j.id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.activeJob) {
        setError(`Another operation (${e.activeJob.type}) is already running. Wait for it to finish.`);
      } else {
        setError(errMsg(e));
      }
    } finally {
      setStarting(false);
    }
  };

  const result = job.job?.status === "succeeded" ? job.job.result : null;
  return { start, error, starting, job, result, dryRun };
}

export function SendResultCard({ result }: { result: DraftSendResult }) {
  const [open, setOpen] = useState<DraftSendRow | null>(null);
  return (
    <Card title={result.summary.queued != null ? "Added to queue" : result.dry_run ? "Dry run result" : "Send result"} description={result.message}>
      <div className="space-y-4" data-testid="send-result">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Metric label={result.summary.queued != null ? "Queued" : "Sent"} value={result.summary.queued ?? result.summary.sent} tone="good" />
          <Metric label="Dry run" value={result.summary.dry_run} />
          <Metric label="Failed" value={result.summary.failed} tone={result.summary.failed ? "bad" : "default"} />
          <Metric label="Skipped" value={result.summary.skipped} tone={result.summary.skipped ? "warn" : "default"} />
        </div>
        {result.skipped.length > 0 && (
          <Alert tone="warning" title="Skipped (nothing was sent to these)">
            <ul className="list-disc pl-4">
              {result.skipped.map((s) => (
                <li key={s.draft_id}>
                  {s.business || `Email ${s.draft_id}`} {s.email && `(${s.email})`}: {s.reason}
                </li>
              ))}
            </ul>
          </Alert>
        )}
        {result.results.length > 0 && (
          <>
            <DataTable<DraftSendRow>
              testId="send-results-table"
              columns={[
                { key: "business", header: "Business" },
                { key: "email", header: "Email" },
                { key: "subject", header: "Subject" },
                { key: "status", header: "Status", render: (r) => <Badge value={r.status} title={r.status} /> },
              ]}
              rows={result.results}
              rowKey={(r, i) => `${r.draft_id}-${i}`}
              onRowClick={(r) => r.body && setOpen(r)}
              searchable={false}
            />
            <p className="text-xs text-slate-500">Click a row to read the email exactly as sent.</p>
          </>
        )}
      </div>
      <Modal open={!!open} title={open?.subject || "Email"} onClose={() => setOpen(null)}>
        <p className="mb-2 text-xs text-slate-500">
          To: {open?.email} · <Badge value={open?.status} />
        </p>
        <pre className="max-h-[60vh] overflow-auto whitespace-pre-wrap font-sans">{open?.body}</pre>
      </Modal>
    </Card>
  );
}
