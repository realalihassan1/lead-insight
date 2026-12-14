// Centralised API client. Every backend call in the UI goes through here.

import type {
  AppSettings,
  CampaignSummary,
  CampaignQueueResponse,
  CampaignQueueItem,
  CrmActive,
  CrmCalendar,
  CrmCampaign,
  CrmDayDetail,
  CrmOverview,
  CrmReport,
  CrmTrend,
  DeliverabilityStats,
  DnsCheck,
  Draft,
  DraftPreview,
  DraftSendResult,
  DraftResult,
  DraftStatus,
  EmailOptions,
  ExtractorJob,
  ExtractorHistoryItem,
  ExportScope,
  FindQualifyResult,
  GenerateResult,
  History,
  Job,
  LastSearch,
  DiscoveryResult,
  IntegrationStatus,
  Lead,
  Proposal,
  ProviderPreset,
  PublicConfig,
  QualifyResult,
  RecipientType,
  SearchRequest,
  SearchResult,
  SenderAccount,
  SendResult,
  SettingsResponse,
  SpamReport,
  Stats,
  WebsiteRecent,
  WebsiteResult,
  WebsiteBatchResult,
  WebsiteDraftBatchResult,
} from "./types";

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  (typeof window !== "undefined" && window.location.hostname !== "localhost" &&
  window.location.hostname !== "127.0.0.1"
    ? "https://cubix-crm-1.onrender.com"
    : "http://127.0.0.1:8000")
).replace(/\/+$/, "");

export type AuthUser = {
  id: number;
  username: string;
  full_name?: string | null;
  email?: string | null;
  role: "admin" | "user";
  status: string;
  created_at?: string | null;
};

/** A registration waiting for an administrator's decision. */
export type RegistrationRequest = AuthUser & { created_at: string };

export function setAccessToken(token: string | null) {
  try {
    if (token) {
      sessionStorage.setItem("cubix.access_token", token);
      localStorage.removeItem("cubix.access_token");
    } else {
      sessionStorage.removeItem("cubix.access_token");
      localStorage.removeItem("cubix.access_token");
    }
  } catch { /* storage unavailable */ }
}

function authHeaders(): Record<string, string> {
  try {
    const token = sessionStorage.getItem("cubix.access_token") || localStorage.getItem("cubix.access_token");
    return token ? { Authorization: `Bearer ${token}` } : {};
  } catch { return {}; }
}

export function accessToken(): string | null {
  try { return sessionStorage.getItem("cubix.access_token") || localStorage.getItem("cubix.access_token"); } catch { return null; }
}

export class ApiError extends Error {
  status: number;
  detail: unknown;
  activeJob?: Job | null;

  constructor(status: number, message: string, detail?: unknown, activeJob?: Job | null) {
    super(message);
    this.status = status;
    this.detail = detail;
    this.activeJob = activeJob;
  }
}

function messageFromDetail(detail: unknown, fallback: string): string {
  if (!detail) return fallback;
  if (typeof detail === "string") return detail;
  // FastAPI / Pydantic validation errors: [{loc, msg, ...}]
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        const item = d as { loc?: unknown[]; msg?: string };
        const field = Array.isArray(item.loc) ? item.loc.filter((x) => x !== "body").join(".") : "";
        const msg = (item.msg || "").replace(/^Value error, /, "");
        return field ? `${field}: ${msg}` : msg;
      })
      .join("; ");
  }
  return fallback;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...authHeaders(), ...(init?.headers || {}) },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      0,
      `Cannot reach the backend at ${API_BASE_URL}. Is the FastAPI server running?`,
    );
  }

  if (res.status === 401 && path !== "/api/auth/login") {
    setAccessToken(null);
    if (typeof window !== "undefined") {
      // Never bounce from an auth screen: that would reload /login forever.
      const onAuthPage = window.location.pathname === "/login" || window.location.pathname === "/signup";
      if (!onAuthPage) {
        window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
      }
    }
    throw new ApiError(401, "Your sign-in has expired or is no longer valid. Please sign in again.");
  }

  if (!res.ok) {
    let body: { detail?: unknown; active_job?: Job } | null = null;
    try {
      body = await res.json();
    } catch {
      /* not JSON */
    }
    throw new ApiError(
      res.status,
      messageFromDetail(body?.detail, `Request failed (HTTP ${res.status})`),
      body?.detail,
      body?.active_job ?? null,
    );
  }

  return (await res.json()) as T;
}

// Coalesce concurrent identical reads (for example, a view and a shared
// workspace widget asking for the same resource at the same time). No stale
// result is kept: every later read still reflects the backend response.
const inFlightGets = new Map<string, Promise<unknown>>();
const get = <T>(path: string): Promise<T> => {
  const auth = authHeaders().Authorization || "anonymous";
  const key = `${auth}:${path}`;
  const current = inFlightGets.get(key);
  if (current) return current as Promise<T>;
  const pending = request<T>(path).finally(() => inFlightGets.delete(key));
  inFlightGets.set(key, pending);
  return pending;
};
const post = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "POST", body: JSON.stringify(body) });
const put = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "PUT", body: JSON.stringify(body) });
const patch = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "PATCH", body: JSON.stringify(body) });
const del = <T>(path: string) => request<T>(path, { method: "DELETE" });

/** Build the ?from=&to=&days=&kind= query used by the CRM endpoints. */
function crmQuery(opts?: { from?: string; to?: string; days?: number; kind?: string }) {
  const q = new URLSearchParams();
  if (opts?.from) q.set("from", opts.from);
  if (opts?.to) q.set("to", opts.to);
  if (opts?.days != null) q.set("days", String(opts.days));
  if (opts?.kind) q.set("kind", opts.kind);
  const s = q.toString();
  return s ? `?${s}` : "";
}

export type AccountInput = Partial<
  Pick<
    SenderAccount,
    | "label"
    | "provider"
    | "from_name"
    | "sender_title"
    | "from_email"
    | "smtp_host"
    | "smtp_port"
    | "security"
    | "username"
    | "account_age"
    | "is_active"
    | "daily_limit"
    | "min_delay_seconds"
    | "warmup_enabled"
    | "warmup_start_limit"
    | "warmup_daily_increase"
    | "dkim_selector"
  >
> & { password?: string };

export type DraftPatch = Partial<Pick<Draft, "subject" | "body" | "recipient_email" | "recipient_type" | "proposal_id" | "sender_account_id">> & {
  allow_repeat?: boolean;
};

export const api = {
  register: (body: { full_name: string; username: string; email: string; password: string; role: "user" | "admin" }) =>
    post<{ user: AuthUser; message: string }>("/api/auth/register", body),
  login: async (body: { username: string; password: string }) => {
    const result = await post<{ access_token: string; token_type: string; user: AuthUser }>("/api/auth/login", body);
    setAccessToken(result.access_token);
    return result;
  },
  logout: () => setAccessToken(null),
  me: () => get<{ user: AuthUser }>("/api/auth/me"),
  registrationRequests: () =>
    get<{ requests: RegistrationRequest[] }>("/api/admin/registration-requests"),
  approveRegistration: (id: number) =>
    post<{ user: AuthUser; message: string }>(`/api/admin/registration-requests/${id}/approve`, {}),
  rejectRegistration: (id: number, reason?: string) =>
    post<{ ok: boolean; status: string; user: AuthUser }>(
      `/api/admin/registration-requests/${id}/reject`,
      { reason: reason?.trim() || null },
    ),
  health: () => get<{ status: string; active_job: Job | null }>("/api/health"),
  config: () => get<PublicConfig>("/api/config"),
  stats: () => get<Stats>("/api/stats"),

  suggestServices: (q: string) =>
    get<{ suggestions: string[] }>(`/api/services/suggest?q=${encodeURIComponent(q)}`),
  states: () => get<{ states: string[]; error: string }>("/api/locations/states"),
  regions: (country: string) => get<{ country: string; regions: Array<{ name: string; code?: string }>; error?: string }>(`/api/locations/regions?country=${encodeURIComponent(country)}`),
  provinces: () => get<{ provinces: Array<{ name: string; code: string }> }>("/api/locations/provinces"),
  uaeProvinces: () => get<{ provinces: Array<{ name: string; code: string }> }>("/api/locations/provinces/uae"),
  pakistanRegions: () => get<{ provinces: Array<{ name: string; code: string }> }>("/api/locations/provinces/pakistan"),
  counties: (state: string) =>
    get<{ counties: string[] }>(`/api/locations/counties?state=${encodeURIComponent(state)}`),

  leads: (status?: string) =>
    get<{ leads: Lead[] }>(`/api/leads${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  qualifiedLeads: () => get<{ leads: Lead[] }>("/api/leads/qualified"),
  sendableLeads: () => get<{ leads: Lead[] }>("/api/leads/sendable"),
  lead: (id: number) => get<Lead>(`/api/leads/${id}`),
  recentQualified: (limit = 50) =>
    get<{ leads: Lead[] }>(`/api/leads/recent-qualified?limit=${limit}`),
  discoveryLeads: (category?: string, q = "", limit?: number) => {
    const params = new URLSearchParams();
    if (category) params.set("category", category);
    if (q) params.set("q", q);
    if (limit) params.set("limit", String(limit));
    const encoded = params.toString();
    const suffix = encoded ? `?${encoded}` : "";
    return get<{ leads: Lead[]; counts: Record<string, number> }>(`/api/discovery/leads${suffix}`);
  },
  clearWebsiteOnlyLeads: () => del<{ deleted: number }>("/api/discovery/leads/website-only"),
  validateDiscoveryCampaignSelection: (lead_ids: number[]) =>
    post<{ leads: Lead[]; rejected: Array<{ lead_id: number; business_name: string; category: string; reason: string }>; search_criteria?: { keyword?: string; state?: string; county?: string } | null }>("/api/discovery/campaign-selection", { lead_ids }),
  discoveryDrafts: (channel: string, status?: string) =>
    get<{ drafts: Draft[]; counts: Record<string, number> }>(`/api/discovery/drafts?channel=${encodeURIComponent(channel)}${status ? `&status=${encodeURIComponent(status)}` : ""}`),
  startDiscoveryReview: (body: { draft_ids: number[]; sender_account_id: number }) =>
    post<{ session_id: string; sender_account: SenderAccount; draft_ids: number[]; total: number; status: string }>("/api/discovery/review-sessions", body),
  discoveryReviewSession: (sessionId: string) =>
    get<{ session_id: string; sender_account: SenderAccount; drafts: Draft[]; total: number; counts: Record<string, number>; all_approved: boolean }>(`/api/discovery/review-sessions/${encodeURIComponent(sessionId)}`),
  sendDiscoveryReviewSession: (sessionId: string, body: { draft_ids: number[]; dry_run: boolean; confirm_live_send: boolean }) =>
    post<Job<DraftSendResult>>(`/api/discovery/review-sessions/${encodeURIComponent(sessionId)}/send`, body),
  createWhatsAppDraft: (body: { lead_id: number; body: string }) =>
    post<{ draft: { id: number; lead_id: number; phone: string; body: string; status: string; context: Record<string, unknown> } }>("/api/discovery/whatsapp-drafts", body),
  whatsappDrafts: () => get<{ drafts: Array<{ id: number; lead_id: number; phone: string; body: string; status: string; context: Record<string, unknown> }> }>("/api/discovery/whatsapp-drafts"),
  discardedLeads: (limit = 200) =>
    get<{ leads: Lead[] }>(`/api/leads/discarded?limit=${limit}`),
  discardLead: (id: number, body: { reason?: string; note?: string }) =>
    post<Lead>(`/api/leads/${id}/discard`, body),
  restoreLead: (id: number) => post<Lead>(`/api/leads/${id}/restore`, {}),
  discardReasons: () => get<{ reasons: string[] }>("/api/leads/discard-reasons"),

  searchBusinesses: (req: SearchRequest) => post<SearchResult>("/api/leads/search", req),
  /** Multi-source discovery (Foursquare + OpenStreetMap + Overture) as a background job. */
  discoverBusinesses: (req: SearchRequest) => post<Job<DiscoveryResult>>("/api/leads/discover", req),
  checkIntegration: (key: "osm" | "overture") => post<IntegrationStatus>(`/api/integrations/${key}/check`, {}),
  findAndQualify: (req: SearchRequest) =>
    post<Job<FindQualifyResult>>("/api/leads/find-and-qualify", req),
  lastSearch: () => get<LastSearch>("/api/leads/last-search"),
  qualify: (req: { keyword: string; state: string; city: string }) =>
    post<Job<QualifyResult>>("/api/leads/qualify", req),
  send: (req: { dry_run: boolean; max_send: number; confirm_live_send: boolean; lead_ids?: number[] }) =>
    post<Job<SendResult>>("/api/campaigns/send", req),

  // --- Review & Send ---
  recipientTypes: () => get<{ types: RecipientType[] }>("/api/recipient-types"),
  proposals: () => get<{ proposals: Proposal[] }>("/api/proposals"),
  drafts: (statuses?: DraftStatus[], campaign?: string) => {
    const q = new URLSearchParams();
    if (statuses?.length) q.set("status", statuses.join(","));
    if (campaign) q.set("campaign", campaign);
    const qs = q.toString();
    return get<{ drafts: Draft[]; counts: Record<DraftStatus, number> }>(`/api/drafts${qs ? `?${qs}` : ""}`);
  },
  draft: (id: number) => get<Draft>(`/api/drafts/${id}`),
  discoveryDraft: (id: number) => get<Draft>(`/api/discovery/drafts/${id}`),
  generateDrafts: (req: {
    lead_ids: number[];
    sender_account_id?: number | null;
    recipient_type?: string;
    proposal_id?: string;
    campaign_name?: string;
    tone?: string;
    channel?: "WEBSITE" | "EMAIL";
    discovery?: boolean;
    search_criteria?: { keyword?: string; state?: string; county?: string };
  }) => post<Job<GenerateResult>>("/api/drafts/generate", req),
  updateDraft: (id: number, body: DraftPatch) => patch<Draft>(`/api/drafts/${id}`, body),
  regenerateDraft: (
    id: number,
    opts: { alternative?: boolean; instructions?: string; part?: "all" | "subject" | "body"; tone?: string },
  ) => post<Draft>(`/api/drafts/${id}/regenerate`, { alternative: false, instructions: "", part: "all", ...opts }),
  approveMany: (draft_ids: number[]) =>
    post<{ approved: number[]; failed: { draft_id: number; reason: string }[] }>("/api/drafts/approve-many", { draft_ids }),
  revertDraft: (id: number) => post<Draft>(`/api/drafts/${id}/revert`, {}),
  approveDraft: (id: number, allow_repeat?: boolean) => post<Draft>(`/api/drafts/${id}/approve`, { allow_repeat }),
  cancelDraft: (id: number) => post<Draft>(`/api/drafts/${id}/cancel`, {}),
  reopenDraft: (id: number) => post<Draft>(`/api/drafts/${id}/reopen`, {}),
  previewDraft: (id: number) => get<DraftPreview>(`/api/drafts/${id}/preview`),
  sendDrafts: (req: { draft_ids: number[]; dry_run: boolean; confirm_live_send: boolean }) =>
    post<Job<DraftSendResult>>("/api/drafts/send", req),
  setLeadRecipientType: (leadId: number, recipient_type: string) =>
    patch<Lead>(`/api/leads/${leadId}/recipient-type`, { recipient_type }),

  // --- Settings ---
  settings: () => get<SettingsResponse>("/api/settings"),
  saveSettings: (body: Partial<AppSettings> | Record<string, unknown>) => put<SettingsResponse>("/api/settings", body),
  suppression: () => get<{ items: { value: string; reason: string; created_at: string }[] }>("/api/suppression"),
  addSuppression: (value: string, reason: string) =>
    post<{ items: { value: string; reason: string; created_at: string }[] }>("/api/suppression", { value, reason }),
  removeSuppression: (value: string) =>
    del<{ items: { value: string; reason: string; created_at: string }[] }>(`/api/suppression?value=${encodeURIComponent(value)}`),

  // --- Sending accounts ---
  accounts: () =>
    get<{ accounts: SenderAccount[]; default_id: number | null; providers: Record<string, ProviderPreset> }>("/api/sender-accounts"),
  account: (id: number) => get<SenderAccount>(`/api/sender-accounts/${id}`),
  createAccount: (body: AccountInput) => post<SenderAccount>("/api/sender-accounts", body),
  updateAccount: (id: number, body: AccountInput) => patch<SenderAccount>(`/api/sender-accounts/${id}`, body),
  deleteAccount: (id: number) => del<{ ok: boolean }>(`/api/sender-accounts/${id}`),
  defaultAccount: (id: number) => post<SenderAccount>(`/api/sender-accounts/${id}/default`, {}),
  clearCooldown: (id: number, reason = "") =>
    post<SenderAccount>(`/api/sender-accounts/${id}/clear-cooldown`, { reason }),
  testAccount: (id: number) =>
    post<{ ok: boolean; message: string; account: SenderAccount }>(`/api/sender-accounts/${id}/test`, {}),
  testEmail: (id: number, to: string) =>
    post<{ ok: boolean; message: string; account: SenderAccount }>(`/api/sender-accounts/${id}/test-email`, { to }),
  dnsCheck: (id: number) => get<DnsCheck>(`/api/sender-accounts/${id}/dns`),

  history: (period: "hour" | "24h" | "month" | "all" = "all") => get<History>(`/api/campaigns/history?period=${period}`),
  campaignQueue: (period: "hour" | "24h" | "month" | "all" = "24h") => get<CampaignQueueResponse>(`/api/campaigns/queue?period=${period}`),
  campaignQueueDetail: (cid: string) => get<CampaignQueueItem>(`/api/campaigns/${encodeURIComponent(cid)}/queue`),
  startCampaign: (cid: string, dry_run: boolean, confirm_live_send = false) =>
    post<CampaignQueueItem>(`/api/campaigns/${encodeURIComponent(cid)}/start`, { dry_run, confirm_live_send }),
  prepareCampaign: (body: { lead_ids: number[]; sender_account_id: number | null; recipient_type: string; proposal_id: string; campaign_name: string; tone: string; discovery?: boolean; search_criteria?: { keyword?: string; state?: string; county?: string } }) =>
    post<{ campaign_id: string; status: string; created_at: string; generation_total: number }>("/api/campaigns/prepare", body),
  cancelCampaign: (cid: string) => post<CampaignQueueItem>(`/api/campaigns/${encodeURIComponent(cid)}/cancel`, {}),
  deliverability: () => get<DeliverabilityStats>("/api/deliverability"),
  pauseCampaign: (cid: string, reason = "") =>
    post<CampaignSummary>(`/api/campaigns/${encodeURIComponent(cid)}/pause`, { reason }),
  resumeCampaign: (cid: string) =>
    post<CampaignSummary>(`/api/campaigns/${encodeURIComponent(cid)}/resume`, {}),

  // --- Website-Based Smart Outreach / Manual Email Generator ---
  emailOptions: () => get<EmailOptions>("/api/email-options"),
  startExtractor: (url: string) => post<ExtractorJob>("/api/business-website-extractor/jobs", { url }),
  extractorJob: (id: string) => get<ExtractorJob>(`/api/business-website-extractor/jobs/${id}`),
  extractorHistory: () => get<{ items: ExtractorHistoryItem[] }>("/api/business-website-extractor/history"),
  markExtractorOutreach: (urls: string[]) => post<{ count: number }>("/api/business-website-extractor/handoff", { urls }),
  async exportExtractorCsv(runId?: string): Promise<void> {
    const suffix = runId ? `?run_id=${encodeURIComponent(runId)}` : "";
    const res = await fetch(`${API_BASE_URL}/api/business-website-extractor/export.csv${suffix}`, { headers: authHeaders(), cache: "no-store" });
    if (!res.ok) throw new ApiError(res.status, `CSV export failed (HTTP ${res.status}).`);
    const blob = await res.blob(); const href = URL.createObjectURL(blob); const a = document.createElement("a");
    a.href = href; a.download = "onexa_extracted_company_urls.csv"; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 10_000);
  },
  analyzeWebsite: (url: string, notes = "") => post<WebsiteResult>("/api/website-outreach/analyze", { url, notes }),
  analyzeWebsites: (urls: string[], source = "manual", sourceLeadIds: Array<number | null> = [], originalSources: string[] = [], sourceCampaignIds: string[] = [], sourceStatuses: string[] = []) =>
    post<WebsiteBatchResult>("/api/website-outreach/analyze-batch", { urls, source, source_lead_ids: sourceLeadIds, original_sources: originalSources, source_campaign_ids: sourceCampaignIds, source_statuses: sourceStatuses }),
  websiteBatches: () => get<{ items: Array<{ id: string; source: string; created_at: string; status: string; total: number; processed: number; emails_found: number; no_email: number; failed: number }> }>("/api/website-outreach/batches"),
  websiteBatch: (id: string) => get<{ id: string; source: string; created_at: string; status: string; total: number; processed: number; emails_found: number; no_email: number; failed: number; items: Array<{ position: number; url: string; source_lead_id: number | null; original_source: string; source_campaign_id: string; source_status: string; status: string; lead_id: number | null; email: string; error: string }> }>(`/api/website-outreach/batches/${encodeURIComponent(id)}`),
  createWebsiteDraftsBatch: (body: { lead_ids: number[]; service_id?: string; tone?: string; instructions?: string; sender_account_id?: number | null }) =>
    post<WebsiteDraftBatchResult>("/api/website-outreach/drafts-batch", body),
  websiteLead: (leadId: number) => get<WebsiteResult>(`/api/website-outreach/${leadId}`),
  websiteRecent: () => get<{ items: WebsiteRecent[] }>("/api/website-outreach/recent"),
  overrideWebsite: (leadId: number, decision: "relevant" | "not_relevant" | null, note = "") =>
    post<WebsiteResult>(`/api/website-outreach/${leadId}/override`, { decision, note }),
  websiteDraft: (
    leadId: number,
    body: { recipient_email: string; service_id?: string; tone?: string; instructions?: string; sender_account_id?: number | null },
  ) => post<DraftResult>(`/api/website-outreach/${leadId}/draft`, body),
  manualDraft: (body: {
    email: string;
    name?: string;
    company?: string;
    industry?: string;
    notes?: string;
    service_id?: string;
    purpose?: string;
    tone?: string;
    instructions?: string;
    sender_account_id?: number | null;
  }) => post<DraftResult>("/api/manual-email/draft", body),
  manualRecent: () => get<{ drafts: Draft[] }>("/api/manual-email/recent"),
  job: <R>(id: string) => get<Job<R>>(`/api/jobs/${id}`),
  jobs: () => get<{ jobs: Job[]; active: Job | null }>("/api/jobs"),

  // --- Custom CRM Part-II: analytics, calendar archive, reports ---
  crmOverview: (opts?: { from?: string; to?: string; days?: number }) =>
    get<CrmOverview>(`/api/crm/overview${crmQuery(opts)}`),
  crmTrend: (opts?: { from?: string; to?: string; days?: number }) =>
    get<CrmTrend>(`/api/crm/trend${crmQuery(opts)}`),
  crmCampaigns: (opts?: { from?: string; to?: string; days?: number }) =>
    get<{ campaigns: CrmCampaign[]; count: number }>(`/api/crm/campaigns${crmQuery(opts)}`),
  crmActive: (hours = 24) => get<CrmActive>(`/api/crm/active?hours=${hours}`),
  crmCalendar: (year: number, month: number) =>
    get<CrmCalendar>(`/api/crm/calendar?year=${year}&month=${month}`),
  crmDay: (date: string) => get<CrmDayDetail>(`/api/crm/day?date=${encodeURIComponent(date)}`),
  crmReports: () => get<{ reports: CrmReport[]; count: number }>("/api/crm/reports"),
  crmSaveReport: (body: { name?: string; from?: string; to?: string; days?: number }) =>
    post<CrmReport>("/api/crm/reports", body),
  crmDeleteReport: (id: number) => del<{ ok: boolean }>(`/api/crm/reports/${id}`),
  crmSpam: (opts?: { from?: string; to?: string }) =>
    get<{ items: SpamReport[]; count: number }>(`/api/crm/spam${crmQuery(opts)}`),
  crmAddSpam: (body: { email: string; campaign_id?: string; lead_id?: number | null; source?: string; note?: string }) =>
    post<SpamReport>("/api/crm/spam", body),
  crmDeleteSpam: (id: number) => del<{ ok: boolean }>(`/api/crm/spam/${id}`),
  /** Direct download URL for the CSV report (used by an <a download> link). */
  crmExportUrl: (opts?: { from?: string; to?: string; days?: number; kind?: "campaigns" | "daily" }) =>
    `${API_BASE_URL}/api/crm/export${crmQuery(opts)}`,

  /**
   * Downloads the real .xlsx produced by the backend (pandas + openpyxl)
   * and triggers a browser download. Returns the filename and row count.
   */
  async exportLeads(scope: ExportScope, ids?: number[]): Promise<{ filename: string; rows: number }> {
    const params = new URLSearchParams({ scope });
    (ids || []).forEach((id) => params.append("ids", String(id)));

    let res: Response;
    try {
      res = await fetch(`${API_BASE_URL}/api/leads/export?${params.toString()}`, {
        cache: "no-store",
        headers: authHeaders(),
      });
    } catch {
      throw new ApiError(0, `Cannot reach the backend at ${API_BASE_URL}.`);
    }
    if (!res.ok) {
      let detail: unknown = null;
      try {
        detail = (await res.json()).detail;
      } catch {
        /* ignore */
      }
      throw new ApiError(res.status, messageFromDetail(detail, `Excel export failed (HTTP ${res.status})`));
    }

    const type = res.headers.get("Content-Type") || "";
    if (!type.includes("spreadsheetml")) {
      throw new ApiError(500, `Unexpected export content type: ${type || "unknown"}`);
    }

    const disposition = res.headers.get("Content-Disposition") || "";
    const match = /filename="?([^"]+)"?/i.exec(disposition);
    const filename = match ? match[1] : `onexa_${scope}_leads.xlsx`;
    const rows = Number(res.headers.get("X-Export-Rows") || "0");

    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);

    return { filename, rows };
  },
};
