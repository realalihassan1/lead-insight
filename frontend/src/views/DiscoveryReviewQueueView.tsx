"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Draft } from "@/lib/types";
import { Alert, Button, Card, Field, inputCls, PageHeader } from "@/components/ui";

export default function DiscoveryReviewQueueView({ sessionId }: { sessionId: string }) {
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [sender, setSender] = useState<any>(null);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [index, setIndex] = useState(0);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [to, setTo] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [live, setLive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = async () => {
    try {
      const result = await api.discoveryReviewSession(sessionId);
      setDrafts(result.drafts); setSender(result.sender_account); setCounts(result.counts);
    } catch (e) { setError(e instanceof ApiError ? e.message : String(e)); }
  };
  useEffect(() => { void load(); }, [sessionId]);
  useEffect(() => {
    const current = drafts[index] || null;
    setDraft(current); setTo(current?.recipient_email || ""); setSubject(current?.subject || ""); setBody(current?.body || "");
  }, [drafts, index]);

  const save = async () => {
    if (!draft) return;
    setBusy(true); setError("");
    try { await api.updateDraft(draft.id, { recipient_email: to, subject, body }); setNotice("Saved. Approval remains per-email."); await load(); }
    catch (e) { setError(e instanceof ApiError ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  const approve = async () => {
    if (!draft) return;
    setBusy(true); setError("");
    try { await api.updateDraft(draft.id, { recipient_email: to, subject, body }); await api.approveDraft(draft.id); setNotice(`Approved email ${index + 1} of ${drafts.length}.`); await load(); }
    catch (e) { setError(e instanceof ApiError ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  const skip = async () => {
    if (!draft) return;
    setBusy(true); setError("");
    try { await api.cancelDraft(draft.id); setNotice(`Skipped email ${index + 1} of ${drafts.length}.`); await load(); setIndex((i) => Math.min(i + 1, Math.max(0, drafts.length - 1))); }
    catch (e) { setError(e instanceof ApiError ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  const sendApproved = async () => {
    const approved = drafts.filter((item) => item.status === "APPROVED").map((item) => item.id);
    if (!approved.length) return setError("No individually approved emails are ready to send.");
    if (live && !window.confirm(`Send ${approved.length} approved email(s) from ${sender?.label || "the selected account"}?`)) return;
    setBusy(true); setError("");
    try {
      const result = await api.sendDiscoveryReviewSession(sessionId, { draft_ids: approved, dry_run: !live, confirm_live_send: live });
      setNotice(result.result?.message || "Approved emails queued."); await load();
    } catch (e) { setError(e instanceof ApiError ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  if (!draft) return <><PageHeader title="Bulk email review" description="Review selected emails one at a time." />{error && <Alert tone="error">{error}</Alert>}<p className="text-sm text-slate-500">No draft selected or this review session is unavailable.</p></>;
  const confidence = draft.context?.information_confidence || "LOW";
  return <>
    <PageHeader title="Bulk email review" description={`Email ${index + 1} of ${drafts.length}: ${draft.business_name}`} actions={<Link href="/discovery" className="text-sm text-brand-700 underline">Return to list</Link>} />
    {error && <Alert tone="error">{error}</Alert>}{notice && <Alert tone="info">{notice}</Alert>}
    {confidence === "LOW" && <Alert tone="warning" title="LOW INFORMATION — MANUAL REVIEW">Limited business information found. Please review carefully before sending.</Alert>}
    <div className="grid gap-6 xl:grid-cols-[1fr_320px]">
      <Card title="Email draft" description={`Status: ${draft.status}`}>
        <div className="space-y-4">
          <Field label="Recipient" htmlFor="queue-to"><input id="queue-to" className={inputCls} value={to} onChange={(e) => setTo(e.target.value)} /></Field>
          <Field label="Subject" htmlFor="queue-subject"><input id="queue-subject" className={inputCls} value={subject} onChange={(e) => setSubject(e.target.value)} /></Field>
          <Field label="Body" htmlFor="queue-body"><textarea id="queue-body" rows={12} className={inputCls} value={body} onChange={(e) => setBody(e.target.value)} /></Field>
          <div className="flex flex-wrap gap-2"><Button variant="secondary" onClick={() => void save()} loading={busy}>Save changes</Button><Button variant="secondary" onClick={() => void skip()} loading={busy}>Skip</Button><Button onClick={() => void approve()} loading={busy} disabled={draft.status === "SENT" || draft.status === "SENDING"}>Approve this email</Button></div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4"><div className="text-sm">{counts.approved || 0} approved · {counts.pending || 0} pending · {counts.sent || 0} sent · {counts.failed || 0} failed · {counts.skipped || 0} skipped</div><label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} />Confirm live send</label><Button onClick={() => void sendApproved()} loading={busy} disabled={!counts.approved}>{live ? "Send approved emails" : "Dry-run approved emails"}</Button></div>
        </div>
      </Card>
      <Card title="Sending account"><p className="font-semibold">{sender?.label || "Unavailable"}</p><p className="text-sm">{sender?.from_name} &lt;{sender?.from_email}&gt;</p><p className="mt-4 text-xs text-slate-500">Account is fixed for this review session. It will not switch automatically.</p><div className="mt-5 flex justify-between"><Button variant="secondary" onClick={() => setIndex((i) => Math.max(0, i - 1))} disabled={index === 0}>Previous</Button><Button variant="secondary" onClick={() => setIndex((i) => Math.min(drafts.length - 1, i + 1))} disabled={index >= drafts.length - 1}>Next</Button></div></Card>
    </div>
  </>;
}
