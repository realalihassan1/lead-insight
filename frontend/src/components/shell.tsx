"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { useEffect, useMemo, useState } from "react";
import { useAppState } from "@/lib/app-state";
import { api } from "@/lib/api";
import { Badge, cx, Modal, ProgressBar, Metric } from "./ui";
import { AnimatedNumber } from "./motion";
import type { CampaignQueueItem, Job as JobType } from "@/lib/types";
import { useAuth } from "./auth-provider";
import { NotificationBell, NotificationsProvider, displayName } from "./notifications";
import { DEFAULT_LAYOUT, LAYOUT_KEY } from "@/lib/layout";
import { OnexaLogo } from "@/components/brand";

type NavItem = { href: string; label: string; icon: string };
type NavGroup = { label: string; items: NavItem[] };

const NAV_GROUPS: NavGroup[] = [
  { label: "Prospecting", items: [
    { href: "/leads", label: "Find businesses", icon: "⌕" },
    { href: "/discovery", label: "Saved prospects", icon: "◎" },
    { href: "/search", label: "Business search", icon: "↗" },
    { href: "/qualify", label: "Qualification", icon: "✓" },
    { href: "/business-website-extractor", label: "Directory imports", icon: "▤" },
  ] },
  { label: "Outreach", items: [
    { href: "/website-outreach", label: "Website outreach", icon: "↗" },
    { href: "/manual-email", label: "Email composer", icon: "✉" },
  ] },
  { label: "Campaigns", items: [
    { href: "/campaign-queue", label: "Campaign queue", icon: "≡" },
    { href: "/history", label: "Campaign activity", icon: "◷" },
  ] },
  { label: "Insights", items: [
    { href: "/crm", label: "Business overview", icon: "▦" },
    { href: "/crm/campaigns", label: "Campaign performance", icon: "↗" },
    { href: "/crm/calendar", label: "Sending calendar", icon: "▣" },
    { href: "/crm/reports", label: "Reports", icon: "▥" },
  ] },
  { label: "Workspace", items: [
    { href: "/settings", label: "Settings", icon: "⚙" },
  ] },
];

const ROUTES: Array<NavItem & { group: string }> = [
  { href: "/", label: "Overview", icon: "⌂", group: "Overview" },
  ...NAV_GROUPS.flatMap((group) => group.items.map((item) => ({ ...item, group: group.label }))),
];
const TABS_KEY = "onexa.workspace-tabs";
const MAX_TABS = 6;

function isCurrent(pathname: string, href: string) {
  if (href === "/" || href === "/crm") return pathname === href;
  return pathname === href || pathname.startsWith(`${href}/`);
}

function routeFor(pathname: string): (NavItem & { group: string }) {
  if (pathname.startsWith("/drafts/")) return { href: pathname, label: "Email review", icon: "✉", group: "Outreach" };
  if (pathname.startsWith("/discovery/review/")) return { href: pathname, label: "Bulk email review", icon: "✉", group: "Outreach" };
  return [...ROUTES].sort((a, b) => b.href.length - a.href.length).find((item) => isCurrent(pathname, item.href))
    || { href: pathname, label: "Workspace", icon: "◈", group: "Workspace" };
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const router = useRouter();
  const { config, configError, dryRun, stats, statsError } = useAppState();
  const { user, signOut } = useAuth();
  const [openGroup, setOpenGroup] = useState<string | null>(null);
  const [tabs, setTabs] = useState<Array<{ href: string; label: string; group: string }>>([]);
  const [tabsReady, setTabsReady] = useState(false);
  const [showWorkspaceTabs, setShowWorkspaceTabs] = useState(true);
  const [commandOpen, setCommandOpen] = useState(false);
  const [commandQuery, setCommandQuery] = useState("");
  const [activeCampaigns, setActiveCampaigns] = useState<number | null>(null);
  const [runningCampaigns, setRunningCampaigns] = useState<CampaignQueueItem[]>([]);
  const [campaignPopupOpen, setCampaignPopupOpen] = useState(false);
  const currentRoute = useMemo(() => routeFor(pathname), [pathname]);
  const accountName = user ? displayName(user) : "Workspace";

  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(`${TABS_KEY}.${user?.id ?? "local"}`) || "[]");
      if (Array.isArray(saved)) setTabs(saved.filter((item) => item && typeof item.href === "string").slice(-MAX_TABS));
    } catch { /* start with the current route */ }
    setTabsReady(true);
  }, [user?.id]);

  useEffect(() => {
    const key = `${LAYOUT_KEY}.${user?.id ?? user?.username ?? "local"}`;
    const loadPreference = () => {
      try {
        const saved = JSON.parse(localStorage.getItem(key) || "null");
        setShowWorkspaceTabs(saved?.workspaceTabs ?? DEFAULT_LAYOUT.workspaceTabs);
      } catch { setShowWorkspaceTabs(DEFAULT_LAYOUT.workspaceTabs); }
    };
    loadPreference();
    window.addEventListener("onexa-layout-change", loadPreference);
    window.addEventListener("storage", loadPreference);
    return () => { window.removeEventListener("onexa-layout-change", loadPreference); window.removeEventListener("storage", loadPreference); };
  }, [user?.id, user?.username]);

  useEffect(() => {
    setOpenGroup(null);
    if (!tabsReady) return;
    setTabs((previous) => {
      const next = [...previous.filter((tab) => tab.href !== pathname), currentRoute].slice(-MAX_TABS);
      try { localStorage.setItem(`${TABS_KEY}.${user?.id ?? "local"}`, JSON.stringify(next)); } catch { /* keep tabs in memory */ }
      return next;
    });
  }, [pathname, currentRoute, tabsReady, user?.id]);

  useEffect(() => {
    const outside = (event: MouseEvent) => {
      if (!(event.target instanceof Element) || !event.target.closest(".workspace-nav-group")) setOpenGroup(null);
    };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setOpenGroup(null); };
    document.addEventListener("click", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("click", outside); document.removeEventListener("keydown", escape); };
  }, []);

  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setCommandOpen(true);
      }
    };
    document.addEventListener("keydown", shortcut);
    return () => document.removeEventListener("keydown", shortcut);
  }, []);

  // Remember the last scroll position for each route so returning to a workspace tab
  // does not always drop the user back at the top of a long table.
  useEffect(() => {
    const key = `onexa.scroll.${user?.id ?? "local"}.${pathname}`;
    let saveTimer: number | undefined;
    const save = () => {
      if (saveTimer) window.clearTimeout(saveTimer);
      saveTimer = window.setTimeout(() => {
        try { sessionStorage.setItem(key, String(window.scrollY)); } catch { /* optional preference */ }
      }, 120);
    };
    const restore = window.requestAnimationFrame(() => {
      try {
        const y = Number(sessionStorage.getItem(key));
        if (Number.isFinite(y) && y > 0) window.scrollTo({ top: y, behavior: "auto" });
      } catch { /* optional preference */ }
    });
    window.addEventListener("scroll", save, { passive: true });
    return () => {
      window.cancelAnimationFrame(restore);
      window.removeEventListener("scroll", save);
      if (saveTimer) window.clearTimeout(saveTimer);
      try { sessionStorage.setItem(key, String(window.scrollY)); } catch { /* optional preference */ }
    };
  }, [pathname, user?.id]);

  useEffect(() => {
    if (!user) return;
    let alive = true;
    const refresh = () => api.campaignQueue("all").then(({ campaigns }) => {
      if (!alive) return;
      const running = campaigns.filter((campaign) => campaign.status === "RUNNING" || campaign.jobs_processing > 0 || campaign.execution_status === "PROCESSING");
      setRunningCampaigns(running);
      setActiveCampaigns(running.length);
    }).catch(() => { if (alive) { setActiveCampaigns(null); setRunningCampaigns([]); } });
    void refresh();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void refresh(); }, 30000);
    return () => { alive = false; window.clearInterval(timer); };
  }, [user]);

  const closeTab = (href: string) => {
    const next = tabs.filter((tab) => tab.href !== href);
    setTabs(next);
    try { localStorage.setItem(`${TABS_KEY}.${user?.id ?? "local"}`, JSON.stringify(next)); } catch { /* keep tabs in memory */ }
    if (href === pathname) router.push(next.at(-1)?.href || "/");
  };

  return (
    <NotificationsProvider>
      <div className="app-root min-h-screen">
        <header className="workspace-header">
          <div className="workspace-header-inner">
            <Link href="/" className="workspace-brand" aria-label="ONEXA Insight overview"><OnexaLogo className="workspace-brand-logo" priority /><span className="workspace-brand-light">INSIGHT</span></Link>
            <nav aria-label="Main navigation" className="workspace-nav">
              <Link href="/" aria-current={pathname === "/" ? "page" : undefined} className={cx("workspace-nav-home", pathname === "/" && "is-active")}>Overview</Link>
              {NAV_GROUPS.map((group) => {
                const active = currentRoute.group === group.label || group.items.some((item) => isCurrent(pathname, item.href));
                const expanded = openGroup === group.label;
                return <div className="workspace-nav-group" key={group.label}>
                  <button type="button" aria-expanded={expanded} aria-haspopup="true" onClick={() => { const opening = !expanded; setOpenGroup(opening ? group.label : null); if (opening) group.items.forEach((item) => router.prefetch(item.href)); }} className={cx("workspace-nav-trigger", active && "is-active", expanded && "is-open")}>{group.label}<span aria-hidden="true">⌄</span></button>
                  {expanded && <div className="workspace-nav-menu" role="menu" aria-label={`${group.label} pages`}>
                    {group.items.map((item) => <Link role="menuitem" key={item.href} href={item.href} onClick={() => setOpenGroup(null)} className={cx("workspace-nav-menu-link", isCurrent(pathname, item.href) && "is-active")}><span aria-hidden="true">{item.icon}</span><span>{item.label}</span><span aria-hidden="true">↗</span></Link>)}
                  </div>}
                </div>;
              })}
            </nav>
            <div className="workspace-header-actions">
              <button type="button" className="workspace-command-trigger" onClick={() => setCommandOpen(true)} aria-label="Jump to a workspace"><span aria-hidden="true">⌕</span><span>Jump to…</span><kbd>Ctrl K</kbd></button>
              <span className={cx("workspace-mode", dryRun ? "is-safe" : "is-live")} title={dryRun ? "Email send actions are in dry-run mode" : "Live email sending is enabled"}>{dryRun ? "DRY RUN" : "LIVE SEND"}</span>
              <Link href="/campaign-queue" className="workspace-campaign-status" onClick={(event) => { if (activeCampaigns) { event.preventDefault(); setCampaignPopupOpen(true); } }} aria-label={`Active campaigns: ${activeCampaigns ?? "unavailable"}`}><span className={cx("status-dot", activeCampaigns ? "is-running" : "")} />{activeCampaigns ?? "—"}<span className="workspace-campaign-label">active</span></Link>
              <details className="workspace-system-status">
                <summary title={configError || "Check configured service connections"}><span className={cx("status-dot", configError ? "is-error" : config ? "is-connected" : "")} />{configError ? "Offline" : config ? "Systems" : "Connecting"}<span aria-hidden="true">⌄</span></summary>
                <div className="workspace-system-menu"><strong>Connected services</strong>{config?.integrations?.length ? config.integrations.map((item) => <IntegrationStatus key={item.key} name={item.name} ok={item.ok} label={item.label} detail={item.detail} checkKey={item.key === "osm" || item.key === "overture" ? item.key : undefined} />) : <p className="text-xs text-slate-500">Service status is unavailable.</p>}{configError && <p className="text-xs text-rose-700">{configError}</p>}</div>
              </details>
              <NotificationBell />
              <details className="workspace-account">
                <summary aria-label="Account menu"><span className="workspace-avatar">{(accountName.trim()[0] || "U").toUpperCase()}</span><span className="workspace-account-name">{accountName}<small>{user?.role}</small></span><span aria-hidden="true">⌄</span></summary>
                <div className="workspace-account-menu"><p>{user?.username ? `@${user.username}` : "ONEXA Insight account"}</p><Link href="/settings">Workspace settings</Link><button type="button" onClick={signOut}>Sign out</button></div>
              </details>
            </div>
          </div>
          {tabsReady && showWorkspaceTabs && <div className="workspace-tabs-wrap"><div className="workspace-tabs" role="tablist" aria-label="Recent workspaces">
            {tabs.map((tab) => <div role="presentation" className={cx("workspace-tab", pathname === tab.href && "is-active")} key={tab.href}><Link role="tab" aria-selected={pathname === tab.href} href={tab.href} title={`${tab.group} · ${tab.label}`}>{tab.label}</Link>{tabs.length > 1 && <button type="button" aria-label={`Close ${tab.label} tab`} onClick={() => closeTab(tab.href)}>×</button>}</div>)}
          </div></div>}
        </header>

        <main className="workspace-main">
          <div className="workspace-content">
            <div className="workspace-page-context"><p><span>{currentRoute.group}</span><span aria-hidden="true">/</span><strong>{currentRoute.label}</strong></p><div className="workspace-connection" title={configError || "API connection configured"}><span className={cx("status-dot", configError ? "is-error" : "is-connected")} />{configError ? "Connection issue" : config ? "Systems ready" : "Connecting"}</div></div>
            {configError && <div role="alert" className="workspace-error"><strong>Backend unavailable</strong><span>{configError}</span></div>}
            <div key={pathname} className="workspace-route-content">{children}</div>
            <footer className="workspace-footer"><span>ONEXA Insight</span><span>Business intelligence · Prospecting · Outreach</span></footer>
          </div>
        </main>
        <Modal open={commandOpen} title="Jump to a workspace" onClose={() => { setCommandOpen(false); setCommandQuery(""); }} size="xl">
          <input autoFocus className="workspace-command-input" value={commandQuery} onChange={(event) => setCommandQuery(event.target.value)} placeholder="Search pages and workflows…" aria-label="Search workspaces" />
          <div className="workspace-command-results" role="listbox" aria-label="Matching workspaces">
            {ROUTES.filter((item) => `${item.group} ${item.label}`.toLowerCase().includes(commandQuery.trim().toLowerCase())).map((item) => <Link key={item.href} href={item.href} role="option" aria-selected={pathname === item.href} onClick={() => { setCommandOpen(false); setCommandQuery(""); }}><span aria-hidden="true">{item.icon}</span><span><small>{item.group}</small>{item.label}</span><kbd>↵</kbd></Link>)}
            {!ROUTES.some((item) => `${item.group} ${item.label}`.toLowerCase().includes(commandQuery.trim().toLowerCase())) && <p className="workspace-command-empty">No matching workspace. Try a shorter search.</p>}
          </div>
        </Modal>
        <Modal open={campaignPopupOpen} title={`Running campaigns (${activeCampaigns ?? "—"})`} onClose={() => setCampaignPopupOpen(false)}>
          {activeCampaigns === null ? <p role="status">Campaign status is currently unavailable.</p> : runningCampaigns.length ? <div className="space-y-2">{runningCampaigns.map((campaign) => <Link key={campaign.id} href="/campaign-queue" onClick={() => setCampaignPopupOpen(false)} className="block rounded-lg border border-slate-200 px-3 py-2.5"><div className="flex items-center justify-between gap-2"><strong>{campaign.name || campaign.id}</strong><Badge value={campaign.status || "RUNNING"} /></div><p className="mt-1 text-xs text-slate-600">{campaign.jobs_processing} processing · {campaign.jobs_pending} queued · {campaign.accepted} accepted</p></Link>)}</div> : <p>No campaigns are running right now.</p>}
        </Modal>
      </div>
    </NotificationsProvider>
  );
}

const STAT_DEFS: Array<{ key: keyof NonNullable<ReturnType<typeof useAppState>["stats"]>; label: string; hint: string; accent: string }> = [
  { key: "businesses_found", label: "Businesses", hint: "Saved lead records", accent: "bg-brand-600" },
  { key: "unique_businesses", label: "Unique businesses", hint: "Distinct business names", accent: "bg-brand-400" },
  { key: "emails_found", label: "Emails found", hint: "Leads with an email", accent: "bg-brand-400" },
  { key: "verified_emails", label: "Verified emails", hint: "Valid or verified", accent: "bg-emerald-600" },
  { key: "quality_leads", label: "Qualified", hint: "Qualified prospects", accent: "bg-emerald-600" },
  { key: "emails_sent", label: "Emails sent", hint: "Accepted sends", accent: "bg-brand-600" },
  { key: "ready_to_send", label: "Ready to send", hint: "Approved and eligible emails", accent: "bg-emerald-600" },
];

export function StatsRow() {
  const { stats, statsError } = useAppState();
  return <div className="workspace-stats-block">
    {statsError && <p role="alert" className="mb-3 text-sm text-rose-700">Could not load statistics: {statsError}</p>}
    <div className="workspace-stats" data-testid="stats">{STAT_DEFS.map((item, index) => <div key={item.key} className="min-w-0" style={{ animationDelay: `${index * 35}ms` }}><Metric label={item.label} value={stats ? <AnimatedNumber value={stats[item.key]} /> : "–"} hint={item.hint} accentColor={item.accent} /></div>)}</div>
  </div>;
}

export function JobPanel({ job, error, title }: { job: JobType | null; error?: string | null; title: string }) {
  const [showLog, setShowLog] = useState(false);
  if (!job && !error) return null;
  const running = job?.status === "running" || job?.status === "queued";
  const current = Math.max(0, job?.progress.current || 0);
  const total = Math.max(0, job?.progress.total || 0);
  const granular = job?.type === "qualify" && total <= 12;
  const itemLabel = job?.progress.message.match(/^Processing\s+(.*)$/i)?.[1]?.trim();
  const steps = ["Checking the business website", "Matching relevant services", "Scoring the lead", "Running AI qualification"];
  return <section className="workspace-job-panel" data-testid="job-panel" aria-live="polite">
    <div className="workspace-job-heading"><div><p className="font-semibold">{title}</p>{job && <Badge value={job.status} />}</div>{job?.logs?.length ? <button type="button" onClick={() => setShowLog((value) => !value)}>{showLog ? "Hide" : "Show"} log ({job.logs.length})</button> : null}</div>
    {running && <><p className="mt-2 text-sm">{granular && itemLabel ? `Evaluating ${itemLabel}` : job?.progress.message || "Working…"}{total > 0 ? ` · ${current} of ${total}` : ""}</p>{granular && <p className="mt-1 text-xs text-slate-500">{steps[(current + 1) % steps.length]}</p>}<ProgressBar current={current} total={total} /></>}
    {error && <p role="alert" className="mt-2 text-sm text-rose-700">{error}</p>}
    {job?.error && <p role="alert" className="mt-2 text-sm text-rose-700">{job.error}</p>}
    {showLog && <ol className="mt-3 max-h-48 overflow-auto rounded-lg bg-slate-50 p-3 text-xs">{job?.logs.map((item, index) => <li key={`${item.t}-${index}`}><time>{item.t}</time> · {item.msg}</li>)}</ol>}
  </section>;
}

function IntegrationStatus({ name, ok, label, detail, checkKey }: { name: string; ok: boolean; label?: string; detail?: string; checkKey?: "osm" | "overture" }) {
  const [checked, setChecked] = useState<{ ok: boolean; message: string } | null>(null);
  const [checking, setChecking] = useState(false);
  const runCheck = async () => {
    if (!checkKey) return;
    setChecking(true);
    try {
      const result = await api.checkIntegration(checkKey);
      setChecked({ ok: Boolean(result.live), message: result.check_detail || result.detail });
    } catch (error) {
      setChecked({ ok: false, message: error instanceof Error ? error.message : String(error) });
    } finally { setChecking(false); }
  };
  return <div className="workspace-integration-row" title={checked?.message || detail}>
    <span><i className={checked ? checked.ok ? "is-good" : "is-bad" : ok ? "is-good" : "is-bad"} />{name}</span>
    <div><small>{checked ? checked.ok ? "reachable" : "connection error" : label || (ok ? "configured" : "not set")}</small>{checkKey && <button type="button" onClick={runCheck} disabled={checking}>{checking ? "Checking…" : "Test"}</button>}</div>
  </div>;
}
