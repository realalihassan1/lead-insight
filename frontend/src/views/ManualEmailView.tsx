"use client";

import { useCallback, useEffect, useState } from "react";
import { DataTable } from "@/components/DataTable";
import { accountLabel, StatusBadge, TONES } from "@/components/drafts";
import { Alert, Button, Card, Field, inputCls, PageHeader } from "@/components/ui";
import { DraftWorkspace, useEmailRefs } from "@/components/workspace";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { Draft } from "@/lib/types";

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

const PURPOSE_LABELS: Record<string, string> = {
  introduction: "Introduce ONEXA",
  upcoming_projects: "Ask about a stated software, web, AI, or automation initiative",
};

const EMPTY = { email: "", name: "", company: "", industry: "", notes: "", service_id: "", purpose: "introduction", tone: "", instructions: "" };

export default function ManualEmailView() {
  const { dataVersion } = useAppState();
  const refs = useEmailRefs();
  const [form, setForm] = useState(EMPTY);
  const [account, setAccount] = useState<number | "">("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [recent, setRecent] = useState<Draft[]>([]);
  const [recentLoading, setRecentLoading] = useState(true);
  const [editorId, setEditorId] = useState<number | null>(null);

  const set = (k: keyof typeof EMPTY, v: string) => setForm((f) => ({ ...f, [k]: v }));

  const loadRecent = useCallback(async () => {
    setRecentLoading(true);
    try {
      setRecent((await api.manualRecent()).drafts);
    } catch {
      /* the list is optional */
    } finally {
      setRecentLoading(false);
    }
  }, []);

  useEffect(() => {
    loadRecent();
  }, [loadRecent, dataVersion]);

  const generate = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const r = await api.manualDraft({
        ...form,
        service_id: form.service_id || undefined,
        sender_account_id: account === "" ? null : account,
      });
      setNotice(
        r.existing
          ? "There is already an open email to this address, so it was opened instead of writing a second one."
          : "Email written. Review it, edit it if needed, then send it.",
      );
      setEditorId(r.draft.id);
      loadRecent();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader
        title="Manual Email Generator"
        description="Create a careful introduction to ONEXA using the recipient's email address and only the additional details you provide."
      />
      {refs.error && (
        <div className="mb-4">
          <Alert tone="error">{refs.error}</Alert>
        </div>
      )}

      <div className="space-y-6">
        <Card title="1. Recipient and email details" description="Add the recipient and choose how the introduction should read. Only the email address is required.">
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              generate();
            }}
          >
            <Alert tone="info" title="General introductory email">
              This is not a website-analyzed or AI-qualified prospect email. The AI only knows what you type here and will not pretend to know the
              recipient’s business.
            </Alert>
            <Field label="Recipient email *" htmlFor="m-email">
              <input id="m-email" type="email" className={inputCls} value={form.email} onChange={(e) => set("email", e.target.value)} placeholder="name@company.com" required />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Name (optional)" htmlFor="m-name">
                <input id="m-name" className={inputCls} value={form.name} maxLength={100} onChange={(e) => set("name", e.target.value)} />
              </Field>
              <Field label="Company (optional)" htmlFor="m-company">
                <input id="m-company" className={inputCls} value={form.company} maxLength={120} onChange={(e) => set("company", e.target.value)} />
              </Field>
            </div>
            <Field label="Industry (optional)" htmlFor="m-industry">
              <input id="m-industry" className={inputCls} value={form.industry} maxLength={120} onChange={(e) => set("industry", e.target.value)} placeholder="e.g. Pool builder" />
            </Field>
            <Field label="Anything else you know (optional)" htmlFor="m-notes" hint="Only facts you are sure about. The AI will use them as given.">
              <textarea id="m-notes" rows={2} className={inputCls} value={form.notes} maxLength={1000} onChange={(e) => set("notes", e.target.value)} />
            </Field>
            <Field label="Service to focus on (optional)" htmlFor="m-service" hint="Focuses the email on one service without claiming they need it.">
              <select id="m-service" className={inputCls} value={form.service_id} onChange={(e) => set("service_id", e.target.value)}>
                <option value="">General introduction (2–3 main services)</option>
                {(refs.options?.services || []).map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.id}. {s.category}
                  </option>
                ))}
              </select>
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Purpose" htmlFor="m-purpose">
                <select id="m-purpose" className={inputCls} value={form.purpose} onChange={(e) => set("purpose", e.target.value)}>
                  {Object.entries(PURPOSE_LABELS).map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Tone" htmlFor="m-tone">
                <select id="m-tone" className={inputCls} value={form.tone} onChange={(e) => set("tone", e.target.value)}>
                  {TONES.map((t) => (
                    <option key={t.key} value={t.key}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <Field label="Send from" htmlFor="m-account">
              <select id="m-account" className={inputCls} value={account} onChange={(e) => setAccount(e.target.value ? Number(e.target.value) : "")}>
                <option value="">Default account</option>
                {refs.accounts.map((x) => (
                  <option key={x.id} value={x.id} disabled={!x.is_active}>
                    {accountLabel(x)}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Extra instructions (optional)" htmlFor="m-instr">
              <input id="m-instr" className={inputCls} value={form.instructions} maxLength={1000} onChange={(e) => set("instructions", e.target.value)} placeholder='e.g. "Keep it under 100 words"' />
            </Field>
            <Button type="submit" className="w-full" loading={busy} disabled={!form.email.trim()}>
              ✎ Write introduction email
            </Button>
            {error && <Alert tone="error">{error}</Alert>}
            {notice && (
              <Alert tone="success" onClose={() => setNotice(null)}>
                {notice}{" "}
                <button type="button" className="font-semibold underline" onClick={() => setForm(EMPTY)}>
                  Start a new one
                </button>
              </Alert>
            )}
          </form>
        </Card>

        <div className="min-w-0">
          <Card title="2. Review and manage emails" description="Open an email to review, edit or send it." actions={<Button variant="secondary" onClick={loadRecent} loading={recentLoading}>Refresh</Button>}>
            <DataTable<Draft>
              testId="manual-recent"
              rows={recent}
              rowKey={(d) => d.id}
              loading={recentLoading}
              onRowClick={(d) => setEditorId(d.id)}
              emptyMessage="No introduction emails yet."
              columns={[
                {
                  key: "recipient_email",
                  header: "To",
                  render: (d) => (
                    <div className="min-w-0">
                      <p className="break-all font-medium text-slate-900">{d.recipient_email}</p>
                      {(d.context?.manual?.name || d.business_name) && (
                        <p className="text-xs text-slate-500">{[d.context?.manual?.name, d.business_name].filter(Boolean).join(" · ")}</p>
                      )}
                    </div>
                  ),
                },
                { key: "proposal_category", header: "Service", render: (d) => d.proposal_category || <span className="text-slate-400">General</span> },
                { key: "subject", header: "Subject", render: (d) => <span className="line-clamp-2">{d.subject}</span> },
                { key: "status", header: "Status", render: (d) => <StatusBadge status={d.status} title={d.error || undefined} /> },
                { key: "created_at", header: "Written", render: (d) => formatDate(d.created_at) },
              ]}
            />
          </Card>
        </div>
      </div>

      <DraftWorkspace draftId={editorId} onClose={() => setEditorId(null)} onChanged={loadRecent} accounts={refs.accounts} proposals={refs.proposals} />
    </>
  );
}
