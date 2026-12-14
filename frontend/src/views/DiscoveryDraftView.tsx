"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Draft } from "@/lib/types";
import { Alert, Button, Card, Field, inputCls, PageHeader } from "@/components/ui";

export default function DiscoveryDraftView({ draftId }: { draftId: number }) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [to, setTo] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [liveConfirmed, setLiveConfirmed] = useState(false);
  const load = async () => {
    try {
      const data = await api.discoveryDraft(draftId);
      setDraft(data); setTo(data.recipient_email); setSubject(data.subject); setBody(data.body); setError("");
    } catch (e) { setError(e instanceof ApiError ? e.message : String(e)); }
  };
  useEffect(() => { void load(); }, [draftId]);

  const save = async () => {
    setBusy(true); setError(""); setMessage("");
    try {
      const saved = await api.updateDraft(draftId, { recipient_email: to, subject, body });
      setDraft(saved); setMessage("Changes saved. Sending requires explicit approval.");
    } catch (e) { setError(e instanceof ApiError ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  const approveAndSend = async () => {
    if (!draft?.sender_account_id) return setError("No sending account is assigned. Create a review session and select an account first.");
    setBusy(true); setError(""); setMessage("");
    try {
      await api.updateDraft(draftId, { recipient_email: to, subject, body });
      await api.approveDraft(draftId);
      const result = await api.sendDrafts({ draft_ids: [draftId], dry_run: !liveConfirmed, confirm_live_send: liveConfirmed });
      setMessage(`${liveConfirmed ? "Approved and queued for live delivery" : "Approved and queued in dry-run mode"}. Job ${result.id} started.`);
      await load();
    } catch (e) { setError(e instanceof ApiError ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  if (!draft) return <><PageHeader title="Email review" description="Review one discovery draft." />{error && <Alert tone="error">{error}</Alert>}</>;
  const context = draft.context || {};
  const low = context.information_confidence === "LOW";
  return <>
    <PageHeader title={`Review email — ${draft.business_name}`} description="Review and edit before any send action." actions={<Link className="text-sm text-brand-700 underline" href="/discovery">Back to business list</Link>} />
    {error && <Alert tone="error">{error}</Alert>}{message && <Alert tone="info">{message}</Alert>}
    {low && <Alert tone="warning" title="LOW INFORMATION — MANUAL REVIEW">Limited business information found. Please review carefully before sending.</Alert>}
    <div className="grid gap-6 xl:grid-cols-[1fr_340px]">
      <Card title="Email preview" description={`Status: ${draft.status}${draft.edited ? " · edited" : ""}`}>
        <div className="space-y-4">
          <Field label="Recipient" htmlFor="review-to"><input id="review-to" className={inputCls} value={to} onChange={(e) => setTo(e.target.value)} /></Field>
          <Field label="Subject" htmlFor="review-subject"><input id="review-subject" className={inputCls} value={subject} onChange={(e) => setSubject(e.target.value)} /></Field>
          <Field label="Message" htmlFor="review-body"><textarea id="review-body" rows={13} className={inputCls} value={body} onChange={(e) => setBody(e.target.value)} /></Field>
          <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" checked={liveConfirmed} onChange={(e) => setLiveConfirmed(e.target.checked)} />Confirm live email sending</label>
          <div className="flex flex-wrap gap-2"><Button variant="secondary" onClick={() => void save()} loading={busy}>Save changes</Button><Button onClick={() => void approveAndSend()} loading={busy} disabled={draft.status === "SENT" || draft.status === "SENDING"}>{liveConfirmed ? "Approve & send live" : "Approve & send (dry run)"}</Button></div>
        </div>
      </Card>
      <Card title="Research & sending">
        <dl className="space-y-3 text-sm"><div><dt className="font-semibold">Sender account</dt><dd>{draft.sender_account ? `${draft.sender_account.label} — ${draft.sender_account.from_name} <${draft.sender_account.from_email}>` : "No account assigned"}</dd></div><div><dt className="font-semibold">Information confidence</dt><dd>{context.information_confidence || "LOW"}</dd></div><div><dt className="font-semibold">Verified information</dt><dd>{(context.verified_facts || []).join(" · ") || "No verified details"}</dd></div><div><dt className="font-semibold">Unknown</dt><dd>{(context.unknowns || []).join(" · ") || "None noted"}</dd></div><div><dt className="font-semibold">Research</dt><dd>{context.website_status || "Listing information"}</dd></div><div><dt className="font-semibold">Previous contact</dt><dd>{context.contact_history_informational?.state || "Unknown"} (informational only)</dd></div></dl>
        <p className="mt-4 text-xs text-slate-500">Current review action uses the existing safe queue and explicit live-send safeguard.</p>
        <div className="mt-4 border-t pt-3"><h3 className="text-sm font-semibold">Review history</h3><ol className="mt-2 space-y-1 text-xs text-slate-500">{(draft as any).history?.map((item: any, i: number) => <li key={i}>{item.created_at}: {item.action} {item.actor ? `by ${item.actor}` : ""}</li>)}</ol></div>
      </Card>
    </div>
  </>;
}
