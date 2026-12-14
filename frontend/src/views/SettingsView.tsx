"use client";

import { useCallback, useEffect, useState } from "react";
import { DataTable } from "@/components/DataTable";
import { Alert, Badge, Button, Card, cx, Field, inputCls, Modal, PageHeader, Toggle } from "@/components/ui";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { AccountInput } from "@/lib/api";
import { useToast } from "@/components/toast";
import { useAuth } from "@/components/auth-provider";
import { formatDate } from "@/lib/format";
import type { AppSettings, DnsCheck, ProviderPreset, RecipientType, SenderAccount, SettingsResponse } from "@/lib/types";
import { applyAppearance, APPEARANCE_KEY, COLOR_NAMES, DEFAULT_APPEARANCE, PALETTES, paletteColors, UI_STYLES } from "@/lib/appearance";
import type { Appearance } from "@/lib/appearance";
import { applyLayout, DEFAULT_LAYOUT, LAYOUT_KEY } from "@/lib/layout";
import type { LayoutConfig } from "@/lib/layout";

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));
type TabKey = "general" | "accounts" | "suppression" | "appearance";

export default function SettingsView() {
  const [tab, setTab] = useState<TabKey>("accounts");
  return (
    <>
      <PageHeader
        title="Settings"
        description="Email settings you can change without editing code. Secrets (API keys, the .env SMTP password) stay in .env; passwords added here are stored encrypted and never shown again."
      />
      <div className="mb-6 flex flex-wrap gap-1 border-b border-slate-200" role="tablist">
        {(
          [
            ["accounts", "Sending accounts"],
            ["general", "Email & AI settings"],
            ["suppression", "Do-not-email list"],
            ["appearance", "Appearance"],
          ] as [TabKey, string][]
        ).map(([k, label]) => (
          <button
            key={k}
            role="tab"
            aria-selected={tab === k}
            onClick={() => setTab(k)}
            className={cx(
              "-mb-px border-b-2 px-4 py-2 text-sm font-medium",
              tab === k ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-700",
            )}
          >
            {label}
          </button>
        ))}
      </div>
      {tab === "general" && <GeneralSettings />}
      {tab === "accounts" && <AccountsPanel />}
      {tab === "suppression" && <SuppressionPanel />}
      {tab === "appearance" && <AppearanceSettings />}
    </>
  );
}

function AppearanceSettings() {
  const [subtab, setSubtab] = useState<"theme" | "layout">("theme");
  return <div className="space-y-5">
    <div className="flex gap-2 border-b border-slate-200" role="tablist" aria-label="Appearance settings">
      {([ ["theme", "Theme"], ["layout", "Layout"] ] as const).map(([key, label]) => <button key={key} role="tab" aria-selected={subtab === key} onClick={() => setSubtab(key)} className={cx("border-b-2 px-4 py-2 text-sm font-medium", subtab === key ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500")}>{label}</button>)}
    </div>
    {subtab === "theme" ? <ThemeSettings /> : <LayoutSettings />}
  </div>;
}

function ThemeSettings() {
  const { user } = useAuth();
  const key = `${APPEARANCE_KEY}.${user?.id ?? user?.username ?? "local"}`;
  const [draft, setDraft] = useState<Appearance>(DEFAULT_APPEARANCE);
  const [saved, setSaved] = useState<Appearance>(DEFAULT_APPEARANCE);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    try {
      const value = localStorage.getItem(key);
      const loaded = value ? { ...DEFAULT_APPEARANCE, ...JSON.parse(value) } : DEFAULT_APPEARANCE;
      setDraft(loaded);
      setSaved(loaded);
      applyAppearance(loaded);
    } catch {
      setDraft(DEFAULT_APPEARANCE);
      setSaved(DEFAULT_APPEARANCE);
      applyAppearance(DEFAULT_APPEARANCE);
    }
  }, [key]);

  const update = (next: Appearance) => {
    setDraft(next);
    applyAppearance(next);
    setNotice("");
  };
  const colors = paletteColors(draft);
  const selectedStyle = UI_STYLES.find(([id]) => id === draft.style)?.[1] || "Modern Enterprise";

  const save = () => {
    localStorage.setItem(key, JSON.stringify(draft));
    applyAppearance(draft);
    setSaved(draft);
    setNotice("Appearance saved for this account.");
  };

  const reset = () => {
    update(DEFAULT_APPEARANCE);
    localStorage.removeItem(key);
    applyAppearance(DEFAULT_APPEARANCE);
    setSaved(DEFAULT_APPEARANCE);
    setNotice("Default appearance restored.");
  };

  const setColor = (index: number, color: string) => {
    const customColors = [...draft.customColors];
    customColors[index] = color;
    update({ ...draft, palette: "custom", customColors });
  };

  const changeHex = (index: number, color: string) => {
    if (!/^#[0-9A-Fa-f]{6}$/.test(color)) return;
    const base = draft.palette === "custom" ? draft.customColors : [...colors];
    const customColors = [...base];
    customColors[index] = color;
    update({ ...draft, palette: "custom", customColors });
  };

  return (
    <div className="space-y-6">
      <Card title="Current theme preview" description={`${selectedStyle} - ${PALETTES.find(p => p.id === draft.palette)?.name || "Custom Colors"} - ${draft.mode}`}>
        <div className="theme-preview" aria-live="polite">
          <div className="theme-preview-topbar"><strong>ONEXA <small>INSIGHT</small></strong><span>Overview</span><span>Prospecting⌄</span><span>Outreach⌄</span><span>Campaigns⌄</span><span>Insights⌄</span></div>
          <div className="theme-preview-main"><div className="theme-preview-header">Your workspace</div><div className="theme-preview-content"><div className="theme-preview-card"><span className="theme-preview-muted">Qualified leads</span><strong>248</strong><button type="button">Primary action</button></div><label className="theme-preview-field">Search<input readOnly value="Construction companies" /></label></div></div>
        </div>
      </Card>

      <Card title="UI design style" description="Choose how surfaces, borders, shadows, and controls look. Your color palette stays independent.">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {UI_STYLES.map(([id, name, description]) => (
            <button key={id} type="button" aria-pressed={draft.style === id} onClick={() => update({ ...draft, style: id })} className={cx("appearance-style-card", draft.style === id && "is-selected")}>
              <div className={`style-sample style-${id}`}>
                <div className="style-sample-heading">Aa <small>Heading</small></div>
                <div className="style-sample-row"><span className="style-sample-card">Card surface</span><span className="style-sample-badge">Status</span></div>
                <div className="style-sample-row"><span className="style-sample-input">Input field</span><span className="style-sample-button">Button</span></div>
              </div>
              <span className="block text-sm font-semibold">{name}</span><span className="mt-1 block text-xs text-slate-500">{description}</span>
            </button>
          ))}
        </div>
      </Card>

      <Card title="Color palette" description="Select a palette separately from the UI style. The custom editor changes the selected palette to Custom Colors.">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {PALETTES.map(palette => (
            <button key={palette.id} type="button" aria-pressed={draft.palette === palette.id} onClick={() => update({ ...draft, palette: palette.id, customColors: palette.id === "custom" ? [...draft.customColors] : draft.customColors })} className={cx("palette-choice", draft.palette === palette.id && "is-selected")}>
              <span className="flex gap-1">{palette.colors.slice(0, 5).map((color, i) => <i key={i} style={{ backgroundColor: color }} />)}</span><span className="mt-2 block text-sm font-semibold">{palette.name}</span>
            </button>
          ))}
        </div>
      </Card>

      <Card title="Appearance mode" description="System follows the device’s light or dark preference.">
        <div className="flex flex-wrap gap-2">{(["light", "dark", "system"] as const).map(mode => <button key={mode} type="button" aria-pressed={draft.mode === mode} onClick={() => update({ ...draft, mode })} className={cx("rounded-lg border px-4 py-2 text-sm font-medium capitalize", draft.mode === mode ? "border-brand-600 bg-brand-50 text-brand-800" : "border-slate-200 hover:bg-slate-50")}>{mode}</button>)}</div>
      </Card>

      <Card title="Custom color editor" description="Choose colors with the picker or enter a HEX value. All 15 semantic colors are available.">
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {COLOR_NAMES.map((name, index) => <Field key={name} label={name} htmlFor={`theme-color-${index}`}><div className="flex gap-2"><input id={`theme-color-${index}`} aria-label={`${name} color picker`} type="color" value={colors[index]} onChange={e => setColor(index, e.target.value)} className="h-10 w-12 cursor-pointer rounded border border-slate-200 p-1"/><input aria-label={`${name} HEX value`} className={inputCls} defaultValue={colors[index]} key={`${draft.palette}-${draft.customColors[index]}-${index}`} pattern="^#[0-9A-Fa-f]{6}$" onChange={e => changeHex(index, e.target.value)} /></div></Field>)}
        </div>
      </Card>

      <div className="flex flex-wrap items-center gap-3"><Button variant="secondary" onClick={reset}>Reset to default</Button><Button onClick={save}>Save appearance</Button>{notice && <span role="status" className="text-sm text-emerald-700">{notice}</span>}{JSON.stringify(draft) !== JSON.stringify(saved) && <span className="text-sm text-slate-500">Unsaved preview changes</span>}</div>
    </div>
  );
}

function LayoutSettings() {
  const { user } = useAuth();
  const key = `${LAYOUT_KEY}.${user?.id ?? user?.username ?? "local"}`;
  const [draft, setDraft] = useState<LayoutConfig>(DEFAULT_LAYOUT);
  const [saved, setSaved] = useState<LayoutConfig>(DEFAULT_LAYOUT);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    try {
      const value = localStorage.getItem(key);
      const loaded = value ? { ...DEFAULT_LAYOUT, ...JSON.parse(value) } : DEFAULT_LAYOUT;
      const safe: LayoutConfig = { position: "top", workspaceTabs: loaded.workspaceTabs !== false };
      setDraft(safe); setSaved(safe); applyLayout(safe); window.dispatchEvent(new Event("onexa-layout-change"));
    } catch { setDraft(DEFAULT_LAYOUT); setSaved(DEFAULT_LAYOUT); applyLayout(DEFAULT_LAYOUT); window.dispatchEvent(new Event("onexa-layout-change")); }
  }, [key]);

  const update = (value: LayoutConfig) => { setDraft(value); applyLayout(value); window.dispatchEvent(new Event("onexa-layout-change")); setNotice(""); };
  const save = () => { localStorage.setItem(key, JSON.stringify(draft)); setSaved(draft); applyLayout(draft); window.dispatchEvent(new Event("onexa-layout-change")); setNotice("Workspace preferences saved for this account."); };
  const reset = () => { localStorage.removeItem(key); setDraft(DEFAULT_LAYOUT); setSaved(DEFAULT_LAYOUT); applyLayout(DEFAULT_LAYOUT); window.dispatchEvent(new Event("onexa-layout-change")); setNotice("Workspace defaults restored."); };

  return <div className="space-y-6">
      <Card title="Workspace navigation" description="Move between product areas from the top bar. Recent workspaces keep a short list of the modules you have visited.">
        <div className="settings-workspace-preview"><div><strong>ONEXA</strong><span>Overview</span><span>Prospecting⌄</span><span>Outreach⌄</span><span>Campaigns⌄</span><span>Insights⌄</span></div><section><span>PROSPECTING</span><strong>Find businesses</strong><p>Recent workspace tabs</p></section></div>
        <div className="mt-5 max-w-xl"><Toggle id="workspace-tabs" checked={draft.workspaceTabs} onChange={(checked) => update({ ...draft, workspaceTabs: checked })} label="Show recent workspace tabs" /><p className="mt-1 text-xs text-slate-500">Recent tabs are saved in this browser for your account. Closing a tab removes it from the list.</p></div>
      </Card>

    <div className="flex flex-wrap items-center gap-3"><Button variant="secondary" onClick={reset}>Reset to default</Button><Button onClick={save}>Save preferences</Button>{notice && <span role="status" className="text-sm text-emerald-700">{notice}</span>}{JSON.stringify(draft) !== JSON.stringify(saved) && <span className="text-sm text-slate-500">Unsaved preference</span>}</div>
  </div>;
}

// ================================================================
// General settings
// ================================================================

function GeneralSettings() {
  const { refreshStats } = useAppState();
  const toast = useToast();
  const [data, setData] = useState<SettingsResponse | null>(null);
  const [form, setForm] = useState<AppSettings | null>(null);
  const [types, setTypes] = useState<RecipientType[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    Promise.all([api.settings(), api.recipientTypes()])
      .then(([s, t]) => {
        setData(s);
        setForm(s.settings);
        setTypes(t.types);
      })
      .catch((e) => setError(errMsg(e)));
  }, []);

  if (!form || !data) return error ? <Alert tone="error">{error}</Alert> : <p className="text-sm text-slate-500">Loading…</p>;

  const set = <K extends keyof AppSettings>(k: K, v: AppSettings[K]) => {
    setForm({ ...form, [k]: v });
    setSaved(false);
  };
  const env = data.env_defaults;

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const r = await api.saveSettings({ ...form, warmup_test_recipients: form.warmup_test_recipients });
      setData(r);
      setForm(r.settings);
      setSaved(true);
      refreshStats();
      toast.success("Your email and AI settings were saved.", "Settings saved");
    } catch (e) {
      setError(errMsg(e));
      toast.error(errMsg(e), "Could not save settings");
    } finally {
      setSaving(false);
    }
  };

  const text = (k: keyof AppSettings, label: string, hint?: string) => (
    <Field label={label} htmlFor={`s-${k}`} hint={hint}>
      <input
        id={`s-${k}`}
        className={inputCls}
        value={String(form[k] ?? "")}
        placeholder={env[k] !== undefined ? `${env[k]} (from .env)` : undefined}
        onChange={(e) => set(k, e.target.value as never)}
      />
    </Field>
  );

  return (
    <div className="space-y-6">
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Sender identity" description="Used in the AI prompt and the email signature. Leave a field empty to use the .env value.">
          <div className="space-y-4">
            {text("sender_name", "Your name", "Shown in the signature. A sending account's 'From name' overrides it for that account.")}
            {text("sender_title", "Job title")}
            {text("sender_company", "Company")}
            {text("sender_website", "Website")}
            {text("sender_email", "Contact email in signature")}
          </div>
        </Card>

        <Card title="Compliance footer" description="Added to the end of every real email (CAN-SPAM asks for a postal address and a way to opt out).">
          <div className="space-y-4">
            <Field label="Company postal address" htmlFor="s-addr" hint="Recommended for US commercial email.">
              <input id="s-addr" className={inputCls} value={form.company_postal_address} onChange={(e) => set("company_postal_address", e.target.value)} />
            </Field>
            <Toggle id="s-optout" checked={form.include_opt_out_line} onChange={(v) => set("include_opt_out_line", v)} label="Include an opt-out line" />
            <Field label="Opt-out text" htmlFor="s-optout-text">
              <textarea id="s-optout-text" rows={2} className={inputCls} value={form.opt_out_text} onChange={(e) => set("opt_out_text", e.target.value)} />
            </Field>
            <Field
              label="Public URL for unsubscribe links"
              htmlFor="s-unsub"
              hint="The address this CRM is reachable at, e.g. https://crm.example.com. Used in the one-click unsubscribe link."
            >
              <input id="s-unsub" className={inputCls} value={form.unsubscribe_base_url} onChange={(e) => set("unsubscribe_base_url", e.target.value)} />
            </Field>
            {!form.company_postal_address && <Alert tone="warning">No postal address set. US law (CAN-SPAM) expects one in commercial email.</Alert>}
            <p className="text-xs text-slate-500">
              Every email gets a <code>List-Unsubscribe</code> header and a one-click unsubscribe link (RFC 8058). Clicking it adds the address to the
              Do-not-email list automatically. When someone replies “unsubscribe”, add them there too.
            </p>
          </div>
        </Card>

        <Card title="AI writing" description="How drafts are generated (Gemini, the provider you already use).">
          <div className="space-y-4">
            <Field label="Default recipient type" htmlFor="s-rtype" hint="Used only when the email address / job title gives no evidence of the recipient's role.">
              <select id="s-rtype" className={inputCls} value={form.default_recipient_type} onChange={(e) => set("default_recipient_type", e.target.value as AppSettings["default_recipient_type"])}>
                <option value="auto">Auto (General Company Email)</option>
                {types.map((t) => (
                  <option key={t.key} value={t.key}>
                    {t.label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Maximum words per email" htmlFor="s-words">
              <input id="s-words" type="number" min={60} max={400} className={inputCls} value={form.ai_max_words} onChange={(e) => set("ai_max_words", Number(e.target.value))} />
            </Field>
            <Field label="Extra instructions for every email" htmlFor="s-instr" hint='e.g. "Always mention our 48-hour turnaround." Only state things that are true.'>
              <textarea id="s-instr" rows={3} className={inputCls} value={form.ai_extra_instructions} onChange={(e) => set("ai_extra_instructions", e.target.value)} />
            </Field>
          </div>
        </Card>

        <Card title="Sending" description="Defaults for Campaigns, Website Outreach and Manual Email.">
          <div className="space-y-4">
            <Toggle id="s-dry" checked={form.default_dry_run} onChange={(v) => set("default_dry_run", v)} label="Dry Run on by default" />
            <Toggle
              id="s-auto"
              checked={form.auto_approve_drafts}
              onChange={(v) => set("auto_approve_drafts", v)}
              label="Emails that pass every check are ready to send"
            />
            <p className="text-xs text-slate-500">
              On: no Approve click per email; you still confirm every send and see each email first. Emails with a problem or warning always wait in
              “Needs attention”. Off: every email needs its own approval.
            </p>
            <Field label="Max emails per run" htmlFor="s-max" hint="1–100.">
              <input id="s-max" type="number" min={1} max={100} className={inputCls} value={form.max_emails_per_run} onChange={(e) => set("max_emails_per_run", Number(e.target.value))} />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Global daily limit" htmlFor="s-glimit" hint="0 = off. Hard cap on real sends per day across every account.">
                <input id="s-glimit" type="number" min={0} max={10000} className={inputCls} value={form.global_daily_limit} onChange={(e) => set("global_daily_limit", Number(e.target.value))} />
              </Field>
              <Field label="Per-campaign daily limit" htmlFor="s-climit" hint="0 = off. Hard cap on real sends per day for one campaign.">
                <input id="s-climit" type="number" min={0} max={10000} className={inputCls} value={form.campaign_daily_limit} onChange={(e) => set("campaign_daily_limit", Number(e.target.value))} />
              </Field>
            </div>
            <p className="text-xs text-slate-500">
              These are safety stops on top of each account’s own daily limit. When a limit is reached, remaining emails are skipped (never sent from another account).
            </p>
            <Toggle
              id="s-block"
              checked={form.block_previously_contacted}
              onChange={(v) => set("block_previously_contacted", v)}
              label="Block emails to previously contacted addresses"
            />
            <p className="text-xs text-slate-500">When on, a follow-up needs “Allow follow-up” ticked on that draft.</p>
            <Field
              label="Warm-up test recipients"
              htmlFor="s-warm"
              hint="Your own inboxes only (comma separated). Test emails can only go to these addresses."
            >
              <textarea
                id="s-warm"
                rows={2}
                className={inputCls}
                value={form.warmup_test_recipients.join(", ")}
                onChange={(e) => set("warmup_test_recipients", e.target.value.split(/[\s,;]+/).filter(Boolean))}
              />
            </Field>
          </div>
        </Card>
      </div>

      {data.footer_preview && (
        <Card title="Footer preview">
          <pre className="whitespace-pre-wrap font-sans text-sm text-slate-700">{data.footer_preview.trim()}</pre>
        </Card>
      )}

      <div className="flex items-center gap-3">
        <Button onClick={save} loading={saving}>
          Save settings
        </Button>
        {saved && <span className="text-sm text-emerald-700">Saved.</span>}
      </div>
      {error && <Alert tone="error">{error}</Alert>}
    </div>
  );
}

// ================================================================
// Sending accounts
// ================================================================

const STATUS_TEXT: Record<SenderAccount["status"], string> = {
  ready: "Ready",
  untested: "Not tested yet",
  error: "Problem",
  cooldown: "Paused",
  limit_reached: "Daily limit reached",
  inactive: "Turned off",
};

function AccountsPanel() {
  const [accounts, setAccounts] = useState<SenderAccount[]>([]);
  const [providers, setProviders] = useState<Record<string, ProviderPreset>>({});
  const [authorized, setAuthorized] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<SenderAccount | "new" | null>(null);

  const load = useCallback(async () => {
    try {
      const [a, s] = await Promise.all([api.accounts(), api.settings()]);
      setAccounts(a.accounts);
      setProviders(a.providers);
      setAuthorized(s.settings.warmup_test_recipients);
      setError(null);
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="space-y-6">
      <Alert tone="info" title="How sending accounts work">
        <ul className="list-disc space-y-1 pl-4">
          <li>Each email is sent from the account chosen on its draft. Every account has its own daily limit and a minimum delay between emails.</li>
          <li>
            <strong>New account</strong> = recently created mailbox. It starts with <strong>warm-up</strong>: a small daily limit that grows a little each day,
            for your real, reviewed emails. <strong>Existing account</strong> = a mailbox with a normal sending history.
          </li>
          <li>Warm-up here never sends fake emails or fake engagement. Test emails go only to your own addresses. It reduces risk but cannot guarantee a provider won’t restrict an account.</li>
          <li>When a provider reports a limit or block, the account pauses automatically. Emails are never moved to another account to get around a limit.</li>
        </ul>
      </Alert>
      <div className="flex justify-end">
        <Button onClick={() => setEditing("new")}>+ Add sending account</Button>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      {accounts.length === 0 && !error && (
        <Card>
          <p className="text-sm text-slate-500">No sending accounts yet. Add one, or set SMTP_* in .env and restart the backend.</p>
        </Card>
      )}
      <div className="grid gap-6 xl:grid-cols-2">
        {accounts.map((a) => (
          <AccountCard key={a.id} account={a} authorized={authorized} onEdit={() => setEditing(a)} onChanged={load} />
        ))}
      </div>
      {editing && (
        <AccountForm
          account={editing === "new" ? null : editing}
          providers={providers}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            load();
          }}
        />
      )}
    </div>
  );
}

function AccountCard({
  account: a,
  authorized,
  onEdit,
  onChanged,
}: {
  account: SenderAccount;
  authorized: string[];
  onEdit: () => void;
  onChanged: () => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(null);
  const [dns, setDns] = useState<DnsCheck | null>(null);
  const [testTo, setTestTo] = useState(authorized[0] || "");
  const [events, setEvents] = useState<SenderAccount["events"] | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [clearOpen, setClearOpen] = useState(false);
  const [clearReason, setClearReason] = useState("");

  const act = async (label: string, fn: () => Promise<unknown>, ok?: (r: unknown) => { tone: "success" | "error" | "info"; text: string }) => {
    setBusy(label);
    setMsg(null);
    try {
      const r = await fn();
      if (ok) setMsg(ok(r));
      onChanged();
    } catch (e) {
      setMsg({ tone: "error", text: errMsg(e) });
    } finally {
      setBusy(null);
    }
  };

  const result = (r: unknown) => {
    const x = r as { ok: boolean; message: string };
    return { tone: x.ok ? ("success" as const) : ("error" as const), text: x.message };
  };

  return (
    <Card
      title={
        <span className="flex flex-wrap items-center gap-2">
          {a.label}
          {a.is_default && <Badge value="DEFAULT" />}
          <Badge value={a.status} title={a.blocked_reason || undefined} />
          <Badge value={a.account_age === "new" ? "NEW ACCOUNT" : "EXISTING ACCOUNT"} />
        </span>
      }
      description={`${a.from_name ? `${a.from_name} <${a.from_email}>` : a.from_email} · ${a.smtp_host}:${a.smtp_port} (${a.security})${a.source === "env" ? " · from .env" : ""}`}
      actions={
        <Button variant="secondary" onClick={onEdit}>
          Edit
        </Button>
      }
    >
      <div className="space-y-4 text-sm">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Stat label="Status" value={STATUS_TEXT[a.status]} />
          <Stat label="Sent today" value={`${a.sent_today} / ${a.effective_daily_limit}`} />
          <Stat label="Min. delay" value={`${a.min_delay_seconds}s`} />
          <Stat label="Last test" value={a.last_test_at ? (a.last_test_ok ? "OK" : "Failed") : "Never"} />
        </div>
        {a.blocked_reason && <Alert tone="warning">{a.blocked_reason}</Alert>}
        {a.last_test_ok === false && a.last_test_error && <Alert tone="error">{a.last_test_error}</Alert>}
        {a.warmup_enabled && (
          <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-[#14532d]">
            Warm-up since {a.warmup_start_date}: started at {a.warmup_start_limit}/day, +{a.warmup_daily_increase} per day, up to {a.daily_limit}/day. Today’s limit:{" "}
            {a.effective_daily_limit}.
          </p>
        )}
        {msg && (
          <Alert tone={msg.tone} onClose={() => setMsg(null)}>
            {msg.text}
          </Alert>
        )}

        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" loading={busy === "test"} onClick={() => act("test", () => api.testAccount(a.id), result)}>
            Test connection
          </Button>
          <Button
            variant="secondary"
            loading={busy === "dns"}
            onClick={async () => {
              setBusy("dns");
              try {
                setDns(await api.dnsCheck(a.id));
              } catch (e) {
                setMsg({ tone: "error", text: errMsg(e) });
              } finally {
                setBusy(null);
              }
            }}
          >
            Check SPF / DKIM / DMARC
          </Button>
          {!a.is_default && a.is_active && (
            <Button variant="secondary" loading={busy === "default"} onClick={() => act("default", () => api.defaultAccount(a.id))}>
              Make default
            </Button>
          )}
          <Button
            variant="secondary"
            loading={busy === "active"}
            onClick={() => act("active", () => api.updateAccount(a.id, { is_active: !a.is_active }))}
          >
            {a.is_active ? "Turn off" : "Turn on"}
          </Button>
          {a.cooldown_until && (
            <Button variant="secondary" loading={busy === "cd"} onClick={() => setClearOpen(true)}>
              Clear pause
            </Button>
          )}
          <Button
            variant="ghost"
            onClick={async () => {
              if (events) return setEvents(null);
              try {
                setEvents((await api.account(a.id)).events || []);
              } catch (e) {
                setMsg({ tone: "error", text: errMsg(e) });
              }
            }}
          >
            {events ? "Hide history" : "Show history"}
          </Button>
          {a.source !== "env" &&
            (confirmDelete ? (
              <>
                <Button variant="danger" loading={busy === "del"} onClick={() => act("del", () => api.deleteAccount(a.id))}>
                  Yes, delete
                </Button>
                <Button variant="ghost" onClick={() => setConfirmDelete(false)}>
                  Keep
                </Button>
              </>
            ) : (
              <Button variant="ghost" onClick={() => setConfirmDelete(true)}>
                Delete
              </Button>
            ))}
        </div>

        <div className="rounded-lg bg-slate-50 p-3">
          <p className="mb-2 text-xs font-medium text-slate-600">Send a test email to one of your own inboxes</p>
          {authorized.length === 0 ? (
            <p className="text-xs text-slate-500">Add your own addresses under Email & AI settings → Warm-up test recipients first.</p>
          ) : (
            <div className="flex flex-wrap gap-2">
              <select className={cx(inputCls, "w-auto min-w-0 flex-1")} value={testTo} onChange={(e) => setTestTo(e.target.value)}>
                {authorized.map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
              <Button variant="secondary" loading={busy === "testmail"} onClick={() => act("testmail", () => api.testEmail(a.id, testTo), result)}>
                Send test
              </Button>
            </div>
          )}
        </div>

        {dns && <DnsResult dns={dns} />}

        <details className="text-xs text-slate-600">
          <summary className="cursor-pointer font-medium text-slate-700">Setup notes for {a.provider}</summary>
          <ul className="mt-1 list-disc space-y-1 pl-4">
            {a.provider_notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </details>

        {events && (
          <div className="max-h-56 overflow-auto rounded-lg border border-slate-200">
            {events.length === 0 ? (
              <p className="p-3 text-xs text-slate-500">No events yet.</p>
            ) : (
              <table className="w-full text-xs">
                <tbody>
                  {events.map((ev, i) => (
                    <tr key={i} className="border-b border-slate-100 align-top">
                      <td className="whitespace-nowrap px-2 py-1 text-slate-500">{formatDate(ev.created_at)}</td>
                      <td className="px-2 py-1">{ev.kind}</td>
                      <td className="px-2 py-1">
                        <Badge value={ev.status === "ok" ? "ready" : "error"} />
                      </td>
                      <td className="px-2 py-1">{ev.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </div>

      <Modal
        open={clearOpen}
        title="Clear this pause"
        onClose={() => setClearOpen(false)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setClearOpen(false)}>
              Cancel
            </Button>
            <Button
              loading={busy === "cd"}
              onClick={async () => {
                setBusy("cd");
                setMsg(null);
                try {
                  await api.clearCooldown(a.id, clearReason.trim());
                  setMsg({ tone: "success", text: "Pause cleared." });
                  setClearOpen(false);
                  setClearReason("");
                  onChanged();
                } catch (e) {
                  setMsg({ tone: "error", text: errMsg(e) });
                } finally {
                  setBusy(null);
                }
              }}
            >
              Clear pause
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          {a.pause_kind === "auth" && (
            <Alert tone="warning">
              This account is paused because SMTP login failed. Fix the credentials and run a successful “Test connection” first — the pause cannot be
              cleared until then.
            </Alert>
          )}
          <Field label="Why are you clearing this pause?" htmlFor="cd-reason" hint="Recorded in the account history.">
            <input
              id="cd-reason"
              className={inputCls}
              value={clearReason}
              onChange={(e) => setClearReason(e.target.value)}
              placeholder="e.g. provider limit lifted"
            />
          </Field>
        </div>
      </Modal>
    </Card>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-slate-200 px-3 py-2">
      <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-0.5 font-semibold text-slate-800">{value}</p>
    </div>
  );
}

function DnsResult({ dns }: { dns: DnsCheck }) {
  const row = (label: string, r: { found: boolean; record: string } | null) => (
    <div className="flex items-start gap-2">
      <span className="w-14 shrink-0 font-medium">{label}</span>
      {r === null ? (
        <span className="text-slate-400">not checked</span>
      ) : r.found ? (
        <span className="break-all text-emerald-700">✓ found — {r.record}</span>
      ) : (
        <span className="text-rose-700">✗ no record found</span>
      )}
    </div>
  );
  return (
    <div className="space-y-1 rounded-lg border border-slate-200 p-3 text-xs">
      <p className="font-medium text-slate-700">DNS for {dns.domain}</p>
      {row("SPF", dns.spf)}
      {row("DKIM", dns.dkim)}
      {row("DMARC", dns.dmarc)}
      {dns.tls && (
        <div className="flex items-start gap-2">
          <span className="w-14 shrink-0 font-medium">TLS</span>
          <span className={dns.tls.used ? "text-emerald-700" : "text-rose-700"}>{dns.tls.note}</span>
        </div>
      )}
      <ul className="mt-1 list-disc space-y-1 pl-4 text-slate-500">
        {dns.notes.map((n) => (
          <li key={n}>{n}</li>
        ))}
      </ul>
    </div>
  );
}

function AccountForm({
  account,
  providers,
  onClose,
  onSaved,
}: {
  account: SenderAccount | null;
  providers: Record<string, ProviderPreset>;
  onClose: () => void;
  onSaved: () => void;
}) {
  const isEnv = account?.source === "env";
  const [f, setF] = useState<AccountInput>(() =>
    account
      ? {
          label: account.label,
          provider: account.provider,
          from_name: account.from_name,
          sender_title: account.sender_title || "",
          from_email: account.from_email,
          smtp_host: account.smtp_host,
          smtp_port: account.smtp_port,
          security: account.security,
          username: account.username,
          account_age: account.account_age,
          daily_limit: account.daily_limit,
          min_delay_seconds: account.min_delay_seconds,
          warmup_enabled: account.warmup_enabled,
          warmup_start_limit: account.warmup_start_limit,
          warmup_daily_increase: account.warmup_daily_increase,
          dkim_selector: account.dkim_selector,
        }
      : {
          provider: "gmail",
          sender_title: "",
          smtp_host: providers.gmail?.host || "smtp.gmail.com",
          smtp_port: providers.gmail?.port || 587,
          security: "starttls",
          account_age: "new",
          daily_limit: 20,
          min_delay_seconds: 10,
          warmup_enabled: true,
          warmup_start_limit: 5,
          warmup_daily_increase: 2,
        },
  );
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const preset = providers[f.provider || "custom"];

  const set = <K extends keyof AccountInput>(k: K, v: AccountInput[K]) => setF((x) => ({ ...x, [k]: v }));

  const pickProvider = (p: string) => {
    const pr = providers[p];
    setF((x) => ({ ...x, provider: p, ...(pr && pr.host ? { smtp_host: pr.host, smtp_port: pr.port, security: pr.security } : {}) }));
  };

  const pickAge = (age: "new" | "existing") => {
    setF((x) => ({
      ...x,
      account_age: age,
      ...(account ? {} : age === "new"
        ? { daily_limit: 20, min_delay_seconds: 10, warmup_enabled: true }
        : { daily_limit: 50, min_delay_seconds: 10, warmup_enabled: false }),
    }));
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const body: AccountInput = isEnv
        ? {
            label: f.label,
            account_age: f.account_age,
            daily_limit: f.daily_limit,
            min_delay_seconds: f.min_delay_seconds,
            warmup_enabled: f.warmup_enabled,
            warmup_start_limit: f.warmup_start_limit,
            warmup_daily_increase: f.warmup_daily_increase,
            dkim_selector: f.dkim_selector,
          }
        : { ...f, ...(password ? { password } : {}) };
      if (account) await api.updateAccount(account.id, body);
      else await api.createAccount(body);
      onSaved();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setSaving(false);
    }
  };

  const num = (k: keyof AccountInput, label: string, hint?: string, min = 0, max = 10000) => (
    <Field label={label} htmlFor={`a-${k}`} hint={hint}>
      <input id={`a-${k}`} type="number" min={min} max={max} className={inputCls} value={Number(f[k] ?? 0)} onChange={(e) => set(k, Number(e.target.value) as never)} />
    </Field>
  );

  return (
    <Modal
      open
      size="xl"
      title={account ? `Edit ${account.label}` : "Add sending account"}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} loading={saving}>
            Save
          </Button>
        </>
      }
    >
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="space-y-4">
          <Field label="Name for this account" htmlFor="a-label">
            <input id="a-label" className={inputCls} value={f.label || ""} placeholder="e.g. David – Gmail" onChange={(e) => set("label", e.target.value)} />
          </Field>
          {isEnv ? (
            <Alert tone="info">This account’s server, username and password come from .env (SMTP_*). Edit .env and restart the backend to change them.</Alert>
          ) : (
            <>
              <Field label="Provider" htmlFor="a-provider">
                <select id="a-provider" className={inputCls} value={f.provider} onChange={(e) => pickProvider(e.target.value)}>
                  {Object.entries(providers).map(([k, p]) => (
                    <option key={k} value={k}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </Field>
              {preset && (
                <ul className="list-disc space-y-1 rounded-lg bg-brand-50 py-2 pl-7 pr-3 text-xs text-brand-900">
                  {preset.notes.map((n) => (
                    <li key={n}>{n}</li>
                  ))}
                </ul>
              )}
              <div className="grid grid-cols-2 gap-3">
                <Field label="From name" htmlFor="a-fname">
                  <input id="a-fname" className={inputCls} value={f.from_name || ""} placeholder="David Sam" onChange={(e) => set("from_name", e.target.value)} />
                </Field>
                <Field label="Signature title (optional)" htmlFor="a-title">
                  <input id="a-title" className={inputCls} value={f.sender_title || ""} placeholder="e.g. Customer Success Specialist" onChange={(e) => set("sender_title", e.target.value)} />
                </Field>
                <Field label="From email" htmlFor="a-femail">
                  <input id="a-femail" type="email" className={inputCls} value={f.from_email || ""} onChange={(e) => set("from_email", e.target.value)} />
                </Field>
              </div>
              <div className="grid grid-cols-[1fr_90px_120px] gap-3">
                <Field label="SMTP server" htmlFor="a-host">
                  <input id="a-host" className={inputCls} value={f.smtp_host || ""} onChange={(e) => set("smtp_host", e.target.value)} />
                </Field>
                <Field label="Port" htmlFor="a-port">
                  <input id="a-port" type="number" className={inputCls} value={f.smtp_port || 587} onChange={(e) => set("smtp_port", Number(e.target.value))} />
                </Field>
                <Field label="Encryption" htmlFor="a-sec">
                  <select id="a-sec" className={inputCls} value={f.security} onChange={(e) => set("security", e.target.value as AccountInput["security"])}>
                    <option value="starttls">STARTTLS</option>
                    <option value="ssl">SSL/TLS</option>
                    <option value="none">None</option>
                  </select>
                </Field>
              </div>
              <Field label="Username" htmlFor="a-user" hint="Usually the full email address.">
                <input id="a-user" className={inputCls} value={f.username || ""} onChange={(e) => set("username", e.target.value)} />
              </Field>
              <Field
                label={f.provider === "gmail" ? "App Password" : "Password"}
                htmlFor="a-pw"
                hint={account?.has_password ? "A password is saved. Leave empty to keep it." : "Stored encrypted. It is never shown again."}
              >
                <input
                  id="a-pw"
                  type="password"
                  autoComplete="new-password"
                  className={inputCls}
                  value={password}
                  placeholder={account?.has_password ? "•••••••• (saved)" : ""}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </Field>
            </>
          )}
        </div>

        <div className="space-y-4">
          <Field label="Is this a new or an existing mailbox?" htmlFor="a-age">
            <div className="grid grid-cols-2 gap-2" id="a-age">
              {(["new", "existing"] as const).map((age) => (
                <button
                  key={age}
                  type="button"
                  onClick={() => pickAge(age)}
                  className={cx(
                    "rounded-lg border px-3 py-2 text-left text-sm",
                    f.account_age === age ? "border-brand-500 bg-brand-50 ring-1 ring-brand-500" : "border-slate-200 hover:bg-slate-50",
                  )}
                >
                  <p className="font-medium">{age === "new" ? "New account" : "Existing account"}</p>
                  <p className="text-xs text-slate-500">
                    {age === "new" ? "Recently created or never used for outreach. Starts with warm-up." : "Has sent normal email for months without problems."}
                  </p>
                </button>
              ))}
            </div>
          </Field>
          <div className="grid grid-cols-2 gap-3">
            {num("daily_limit", "Daily limit", preset ? `Provider ceiling ≈ ${preset.max_daily}/day. Stay well below it.` : undefined, 1, preset?.max_daily || 2000)}
            {num("min_delay_seconds", "Seconds between emails", "Spacing between sends from this account.", 0, 3600)}
          </div>
          <Toggle id="a-warm" checked={!!f.warmup_enabled} onChange={(v) => set("warmup_enabled", v)} label="Warm-up: grow the daily limit slowly" />
          {f.warmup_enabled && (
            <div className="grid grid-cols-2 gap-3">
              {num("warmup_start_limit", "Start at (per day)", undefined, 1, 100)}
              {num("warmup_daily_increase", "Add per day", undefined, 0, 50)}
            </div>
          )}
          <Field label="DKIM selector (optional)" htmlFor="a-dkim" hint="Only for your own domain. Google Workspace usually uses “google”.">
            <input id="a-dkim" className={inputCls} value={f.dkim_selector || ""} onChange={(e) => set("dkim_selector", e.target.value)} />
          </Field>
        </div>
      </div>
      {error && (
        <div className="mt-4">
          <Alert tone="error">{error}</Alert>
        </div>
      )}
    </Modal>
  );
}

// ================================================================
// Suppression list
// ================================================================

function SuppressionPanel() {
  const toast = useToast();
  const [items, setItems] = useState<{ value: string; reason: string; created_at: string }[]>([]);
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .suppression()
      .then((r) => setItems(r.items))
      .catch((e) => setError(errMsg(e)));
  }, []);

  const add = async () => {
    setBusy(true);
    setError(null);
    try {
      setItems((await api.addSuppression(value, reason)).items);
      toast.success(`${value.trim()} will not be emailed.`, "Added to do-not-email list");
      setValue("");
      setReason("");
    } catch (e) {
      setError(errMsg(e));
      toast.error(errMsg(e), "Could not add address");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid gap-6 xl:grid-cols-[380px_1fr]">
      <Card title="Add to do-not-email list" description="Use this for anyone who asked not to be contacted. Open drafts to them are cancelled automatically.">
        <div className="space-y-4">
          <Field label="Email or @domain" htmlFor="sup-v" hint="name@company.com blocks one address; @company.com blocks the whole company.">
            <input id="sup-v" className={inputCls} value={value} onChange={(e) => setValue(e.target.value)} />
          </Field>
          <Field label="Reason (optional)" htmlFor="sup-r">
            <input id="sup-r" className={inputCls} value={reason} placeholder="Replied unsubscribe" onChange={(e) => setReason(e.target.value)} />
          </Field>
          <Button onClick={add} loading={busy} disabled={!value.trim()}>
            Add
          </Button>
          {error && <Alert tone="error">{error}</Alert>}
        </div>
      </Card>
      <Card title={`Do-not-email list (${items.length})`}>
        <DataTable
          rows={items}
          rowKey={(r) => r.value}
          emptyMessage="Nobody on the list."
          columns={[
            { key: "value", header: "Address / domain" },
            { key: "reason", header: "Reason" },
            { key: "created_at", header: "Added", render: (r) => formatDate(r.created_at) },
            {
              key: "_remove",
              header: "",
              render: (r) => (
                <button
                  className="text-xs text-rose-700 underline"
                  onClick={async () => {
                    try {
                      setItems((await api.removeSuppression(r.value)).items);
                      toast.info(`${r.value} can be emailed again.`, "Removed from list");
                    } catch (e) {
                      setError(errMsg(e));
                      toast.error(errMsg(e), "Could not remove address");
                    }
                  }}
                >
                  Remove
                </button>
              ),
            },
          ]}
        />
      </Card>
    </div>
  );
}
