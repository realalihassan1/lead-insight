// Mirrors database/db.py FIELDS (+ id) and the extra keys returned by the
// QUALIFY pipeline. Values come straight from SQLite / Python dicts.

export interface Lead {
  id?: number;
  /** Coordinates of the physical place, present on live discovery results. */
  search_latitude?: number | null;
  search_longitude?: number | null;
  /** Multi-source discovery provenance (informational only). */
  sources?: string[];
  provider_ids?: string[];
  field_sources?: Record<string, string>;
  /** Informational history flags. They never hide a result. */
  previously_discovered?: boolean;
  previously_contacted?: boolean;
  last_contacted_at?: string;
  campaigns?: string[];
  business_name: string;
  website: string;
  industry: string;
  description: string;
  contact_name: string;
  job_title: string;
  email: string;
  phone: string;
  address: string;
  city: string;
  county: string;
  state: string;
  country: string;
  zip_code: string;
  linkedin_url: string;
  source: string;
  business_lead_type?: "WEBSITE" | "EMAIL" | "CONTACT" | "DISCARDED";
  website_status?: string;
  has_website?: boolean;
  has_email?: boolean;
  website_presence?: "WITH_WEBSITE" | "WITHOUT_WEBSITE";
  website_email_section?: "WITH_WEBSITE_EMAIL" | "WITHOUT_WEBSITE_EMAIL" | "WEBSITE_ONLY" | "DISCARDED_NO_WEBSITE_EMAIL";
  draft_eligible?: boolean;
  information_confidence?: "HIGH" | "MEDIUM" | "LOW";
  information_confidence_reason?: string;
  verified_facts?: string[];
  inferred_opportunities?: string[];
  unknowns?: string[];
  /** Which FIND BUSINESSES run produced this lead (search_runs.id). */
  search_batch?: string;
  lead_score: number;
  lead_status: string;
  email_status: string;
  email_sent: number;
  sender_name: string;
  campaign_id: string;
  created_at: string;
  updated_at: string;
  sent_at: string;
  ai_analysis: string | Record<string, unknown> | null;
  services: string;
  // Saved by QUALIFY (see database/db.py EXTRA_FIELDS)
  recipient_type?: RecipientTypeKey | "" | null;
  recipient_type_source?: string | null;
  recipient_type_evidence?: string | null;
  prospect_fit?: ProspectFit | "" | null;
  fit_reason?: string | null;
  proposal_id?: string | null;
  proposal_category?: string | null;
  proposal_lines?: string | string[] | null;
  // Recent-qualified list + manual discard (see database/db.py)
  qualified_at?: string | null;
  discard_reason?: string | null;
  discarded_at?: string | null;
  previous_status?: string | null;
  /** Latest email draft for this lead, added by /api/leads/recent-qualified. */
  draft_id?: number | null;
  draft_status?: DraftStatus | null;
  draft_campaign_id?: string | null;
  /** Discard audit fields added by /api/leads/discarded. */
  discard_reason_log?: string | null;
  discard_note?: string | null;
  discard_logged_at?: string | null;
  // Present only in QUALIFY results (not persisted, same as the original)
  proposal_lead_quality?: string;
  proposal_lead_quality_score?: number;
  proposal_lead_quality_reasons?: string[];
  recommended_proposal?: string | null;
  recommended_proposal_id?: string | number | null;
  proposal_relevance_score?: number;
  relevant_proposal_lines?: string[];
  competitor_signals?: unknown[];
  proposal_matches?: unknown[];
  proposal_analysis_error?: string;
  last_error?: string;
  [key: string]: unknown;
}

export const LEAD_FIELDS: (keyof Lead)[] = [
  "id",
  "business_name",
  "website",
  "industry",
  "description",
  "contact_name",
  "job_title",
  "email",
  "phone",
  "address",
  "city",
  "county",
  "state",
  "country",
  "zip_code",
  "linkedin_url",
  "source",
  "lead_score",
  "lead_status",
  "email_status",
  "email_sent",
  "sender_name",
  "campaign_id",
  "created_at",
  "updated_at",
  "sent_at",
  "ai_analysis",
  "services",
  "recipient_type",
  "recipient_type_source",
  "recipient_type_evidence",
  "prospect_fit",
  "fit_reason",
  "proposal_id",
  "proposal_category",
  "proposal_lines",
];

export interface Stats {
  businesses_found: number;
  unique_businesses: number;
  emails_found: number;
  verified_emails: number;
  quality_leads: number;
  ready_to_send: number;
  emails_sent: number;
}

export interface PublicConfig {
  dry_run_default: boolean;
  max_emails_per_run: number;
  gemini_model: string;
  sender: {
    name: string;
    title: string;
    company: string;
    website: string;
    email: string;
    from_address: string;
  };
  configured: {
    gemini: boolean;
    foursquare: boolean;
    smtp: boolean;
    email_finder: boolean;
    email_verification: boolean;
    osm?: boolean;
    overture?: boolean;
  };
  /** Ordered integrations for the status panel (status only, never secrets). */
  integrations?: IntegrationStatus[];
  smtp: { host: string; port: number; tls: boolean };
  counties_error: string;
}

export type JobStatus = "queued" | "running" | "succeeded" | "failed";

export interface Job<R = unknown> {
  id: string;
  type: "search" | "qualify" | "find_qualify" | "send" | "drafts" | "discovery_review";
  /** Intermediate results published while the job runs (business discovery). */
  partial?: DiscoveryPartial | null;
  params: Record<string, unknown>;
  status: JobStatus;
  progress: { current: number; total: number; message: string };
  logs: { t: string; msg: string }[];
  result: R | null;
  error: string | null;
  error_type: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface ExtractorResult {
  company_url: string;
  extraction_status: string;
  outreach_status: string;
  is_duplicate: number;
}

export interface ExtractorStats {
  profiles_inspected: number;
  eligible_urls_found: number;
  duplicate_urls_skipped: number;
  profiles_without_website: number;
  failed_profiles: number;
  results: ExtractorResult[];
}

export interface ExtractorJob {
  id: string;
  run_id: string;
  status: JobStatus;
  progress: { current: number; total: number; message: string };
  error?: string | null;
  stats: ExtractorStats;
}

export interface ExtractorHistoryItem {
  company_url: string;
  first_seen_at: string;
  extraction_status: string;
  outreach_status: string;
  lead_id?: number;
}
export interface SearchRequest {
  keyword: string;
  country: string;
  state: string;
  county: string;
  province?: string;
  emirate?: string;
  administrative_region?: string;
  district?: string;
  city: string;
  zip_code: string;
  /** Optional maximum; used only when quantity_enabled is true. */
  limit?: number | null;
  quantity_enabled?: boolean;
  search_sources?: string[];
}

export interface SearchResult {
  raw_count: number;
  unique_count: number;
  leads: Lead[];
  job_id: string;
  stats: Stats;
  batch?: string;
  batch_size?: number;
  provider_summary?: {
    returned: Record<string, number>;
    duplicates: number;
    unique: number;
    regions_searched: number;
    provider_errors: Record<string, string>;
    partial: boolean;
  };
}

export type ProviderRunStatus = "success" | "partial" | "failed" | "not_configured" | "pending" | "running" | "skipped";

export interface ProviderReport {
  status: ProviderRunStatus;
  returned: number;
  in_results: number;
  unique_contributed: number;
  regions_searched: number;
  regions_not_searched: number;
  requests: number;
  errors: string[];
  timeouts: number;
  seconds: number;
  note: string;
}

export interface DiscoveryArea {
  bbox: number[] | null;
  label: string;
  source: string;
  precision: "polygon" | "bbox" | "approximate" | "none";
  note: string;
  matched_name: string;
  has_polygon: boolean;
}

export interface DiscoverySummary {
  returned: Record<string, number>;
  raw_total: number;
  duplicates: number;
  unique: number;
  displayed: number;
  regions_searched: Record<string, number>;
  providers: Record<string, ProviderReport>;
  provider_errors: Record<string, string>;
  partial: boolean;
  area: DiscoveryArea;
  previously_discovered: number;
  max_results: number | null;
  outside_boundary: number;
  not_configured: string[];
}

export interface DiscoveryResult {
  raw_count: number;
  unique_count: number;
  leads: Lead[];
  batch: string;
  batch_size: number;
  provider_summary: DiscoverySummary;
}

export interface DiscoveryPartial {
  leads: Lead[];
  unique_count: number;
  finished: string[];
  pending: string[];
  counts: Record<string, number>;
  statuses?: Record<string, ProviderRunStatus>;
}

export interface IntegrationStatus {
  key: string;
  name: string;
  status: "configured" | "public" | "not_configured" | "pending_dataset" | "disabled" | "error";
  label: string;
  ok: boolean;
  detail: string;
  live?: boolean;
  check_detail?: string;
}

export interface QualifyResult {
  processed: number;
  skipped_sent: number;
  ai_enabled: boolean;
  status_counts: Record<string, number>;
  leads: Lead[];
  batch?: string;
  batch_total?: number;
  batch_run?: Record<string, unknown>;
}

export interface FindQualifySummary {
  businesses_found: number;
  qualified: number;
  unqualified: number;
  needs_review: number;
  valid_emails: number;
  no_email: number;
  sendable: number;
}

export interface FindQualifyResult {
  search: {
    raw_count: number;
    unique_count: number;
    batch: string;
    batch_size: number;
  };
  summary: FindQualifySummary;
  leads: Lead[];
  batch: string;
  status_counts: Record<string, number>;
  ai_enabled: boolean;
  processed: number;
  skipped_sent: number;
}

export interface SearchRun {
  id: number;
  keyword: string;
  country: string;
  state: string;
  county: string;
  city: string;
  zip_code: string;
  limit_n: number;
  raw_count: number;
  unique_count: number;
  created_at: string;
}

export interface LastSearch {
  run: SearchRun | null;
  leads: Lead[];
}

export interface SendResultRow {
  lead_id: number | null;
  business: string;
  email: string;
  subject: string;
  body: string;
  status: string;
}

export interface SendResult {
  dry_run: boolean;
  max_send: number;
  total_leads: number;
  sendable_count: number;
  debug: Record<string, string | number>[];
  campaign_id: string | null;
  outcome: "no_leads" | "insufficient" | "completed";
  message: string;
  results: SendResultRow[];
  summary: { sent: number; dry_run: number; failed: number };
}

export interface EmailLogRow {
  id: number;
  campaign_id: string;
  lead_id: number | null;
  business_name: string;
  email: string;
  subject: string;
  body: string;
  status: string;
  error: string;
  dry_run: number;
  created_at: string;
}

export type CampaignKind = "bulk" | "website" | "manual";

export interface CampaignSummary {
  campaign_id: string;
  name: string;
  created_at?: string | null;
  kind: CampaignKind;
  proposal_category: string;
  started_at: string | null;
  sent: number;
  dry_run: number;
  failed: number;
  total: number;
  source: "email_log" | "leads" | "campaigns";
  /** Number of drafts per status in this campaign. */
  drafts: Partial<Record<DraftStatus, number>>;
  /** Safety stop: no draft in a paused campaign is sent until it is resumed. */
  paused?: boolean;
  pause_reason?: string;
  paused_at?: string | null;
  paused_by_failures?: boolean;
}

export type QueueJobStatus = "PENDING" | "PROCESSING" | "RETRYING" | "ACCEPTED" | "DRY_RUN" | "FAILED" | "CANCELLED";

export interface CampaignQueueJob {
  id: number;
  campaign_id: string;
  draft_id: number;
  recipient_email: string;
  status: QueueJobStatus;
  dry_run: number;
  attempts: number;
  created_at: string;
  updated_at: string;
  available_at: string;
  claimed_at: string | null;
  accepted_at: string | null;
  error: string | null;
  subject?: string;
  business_name?: string;
  recipient_name?: string;
  message_id?: string | null;
}

export interface CampaignQueueItem {
  id: string;
  name: string;
  kind: CampaignKind;
  status: string;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  paused: boolean;
  cancelled: boolean;
  pause_reason?: string;
  jobs_total: number;
  jobs_pending: number;
  jobs_retrying: number;
  next_retry_at?: string | null;
  next_retry_reason?: string | null;
  jobs_processing: number;
  accepted: number;
  delivered: number;
  bounced: number;
  failed: number;
  dry_run: number;
  cancelled_jobs: number;
  processed: number;
  progress: number;
  execution_status?: string | null;
  generation_processed?: number;
  generation_total?: number;
  generation_message?: string;
  generation_error?: string | null;
  drafts_total?: number;
  drafts_ready?: number;
  drafts_review?: number;
  jobs?: CampaignQueueJob[];
}

export interface CampaignQueueResponse {
  campaigns: CampaignQueueItem[];
  period?: "hour" | "24h" | "month" | "all";
  totals: {
    campaigns: number;
    active: number;
    queued: number;
    retrying: number;
    processing: number;
    processed: number;
    accepted: number;
    delivered: number;
    bounced: number;
    failed: number;
  };
  delivery_note: string;
}

export interface History {
  campaigns: CampaignSummary[];
  log: EmailLogRow[];
  sent_leads: Lead[];
  period?: "hour" | "24h" | "month" | "all";
}

export type ExportScope = "qualified" | "all" | "sendable" | "sent";

// ---------------------------------------------------------------
// Review & Send workflow, sending accounts, settings
// ---------------------------------------------------------------

export type RecipientTypeKey = "owner" | "technical" | "general" | "sales";
export type ProspectFit = "customer" | "partner" | "competitor" | "uncertain";
export type DraftStatus = "DRAFT" | "AWAITING_REVIEW" | "APPROVED" | "SENDING" | "SENT" | "FAILED" | "CANCELLED";

export interface RecipientType {
  key: RecipientTypeKey;
  label: string;
  examples: string;
  cta: string;
}

export interface Proposal {
  id: string;
  category: string;
  subject: string;
  body: string;
}

export interface ContactHistory {
  state: "new" | "previously_contacted";
  sent_count: number;
  last_sent_at: string | null;
}

export type DraftKind = "bulk" | "website" | "manual";

export interface DraftContext {
  kind?: DraftKind;
  tone?: string;
  instructions?: string;
  auto_approved?: boolean;
  website?: Partial<WebsiteAnalysis>;
  manual?: { name?: string; company?: string; industry?: string; notes?: string; purpose?: string };
  recipient_type_label?: string;
  recipient_type_source?: "user" | "rule" | "ai" | "default";
  recipient_type_evidence?: string;
  prospect_fit?: ProspectFit;
  fit_reason?: string;
  proposal_category?: string;
  proposal_lines?: string[];
  lead_score?: number;
  lead_status?: string;
  industry?: string;
  city?: string;
  state?: string;
  business_lead_type?: "WEBSITE" | "EMAIL" | "CONTACT" | "DISCARDED";
  discovery_channel?: "WEBSITE" | "EMAIL";
  low_information_warning?: string;
  contact_name?: string;
  job_title?: string;
  contact_history?: ContactHistory;
  ai_notes?: Record<string, unknown>;
  information_confidence?: "HIGH" | "MEDIUM" | "LOW";
  verified_facts?: string[];
  unknowns?: string[];
  website_status?: string;
  contact_history_informational?: ContactHistory;
}

export interface Draft {
  id: number;
  lead_id: number;
  recipient_email: string;
  recipient_name: string;
  business_name: string;
  website: string;
  recipient_type: RecipientTypeKey;
  recipient_type_label: string;
  proposal_id: string;
  proposal_category: string;
  sender_account_id: number | null;
  generated_subject: string;
  generated_body: string;
  subject: string;
  body: string;
  status: DraftStatus;
  source: "ai" | "template";
  variant: number;
  edited: number;
  allow_repeat: number;
  context: DraftContext;
  error: string | null;
  message_id: string | null;
  campaign_id: string | null;
  created_at: string;
  updated_at: string;
  approved_at: string | null;
  sent_at: string | null;
  contact_state?: "new" | "previously_contacted";
  problems?: string[];
  warnings?: string[];
  sender_account?: SenderAccount | null;
}

export interface DraftPreview {
  from: string;
  to: string;
  subject: string;
  body: string;
  list_unsubscribe: string;
  unsubscribe_url?: string;
}

export interface GenerateResult {
  created: number[];
  created_count: number;
  ready_count: number;
  needs_attention_count: number;
  campaign_id: string | null;
  campaign_name: string | null;
  skipped: { lead_id: number; business: string; reason: string }[];
}

export interface DraftSendRow {
  draft_id: number;
  lead_id: number;
  business: string;
  email: string;
  subject: string;
  body: string;
  status: string;
  message_id?: string;
}

export interface DraftSendResult {
  dry_run: boolean;
  campaign_id: string | null;
  campaign_ids?: string[];
  results: DraftSendRow[];
  skipped: { draft_id: number; business: string; email: string; reason: string }[];
  summary: { sent: number; dry_run: number; failed: number; skipped: number; queued?: number };
  message: string;
}

export interface SenderEvent {
  kind: string;
  status: string;
  detail: string;
  created_at: string;
}

export interface SenderAccount {
  id: number;
  label: string;
  source: "env" | "db";
  provider: string;
  from_name: string;
  sender_title?: string;
  from_email: string;
  smtp_host: string;
  smtp_port: number;
  security: "starttls" | "ssl" | "none";
  username: string;
  has_password: boolean;
  account_age: "new" | "existing";
  is_active: boolean;
  is_default: boolean;
  daily_limit: number;
  effective_daily_limit: number;
  sent_today: number;
  remaining_today: number;
  min_delay_seconds: number;
  warmup_enabled: boolean;
  warmup_start_date: string | null;
  warmup_start_limit: number;
  warmup_daily_increase: number;
  dkim_selector: string;
  last_test_at: string | null;
  last_test_ok: boolean | null;
  last_test_error: string;
  cooldown_until: string | null;
  /** Why the account is paused: "" | "auth" | "quota" | "backoff". */
  pause_kind?: "" | "auth" | "quota" | "backoff";
  /** Consecutive connection/temporary failures (drives the backoff). */
  consecutive_failures?: number;
  last_send_at: string | null;
  status: "ready" | "untested" | "error" | "cooldown" | "limit_reached" | "inactive";
  blocked_reason: string | null;
  provider_notes: string[];
  events?: SenderEvent[];
}

export interface ProviderPreset {
  label: string;
  host: string;
  port: number;
  security: "starttls" | "ssl" | "none";
  max_daily: number;
  notes: string[];
}

export interface DnsCheck {
  domain: string;
  checked_at: string;
  free_provider: boolean;
  spf: { found: boolean; record: string } | null;
  dmarc: { found: boolean; record: string } | null;
  dkim: { found: boolean; selector: string; record: string } | null;
  tls: { mode: string; used: boolean; note: string } | null;
  notes: string[];
}

export interface DeliverabilityStats {
  sent: number;
  dry_run: number;
  failed: number;
  attempted: number;
  sent_today: number;
  failed_today: number;
  permanent_bounces: number;
  permanent_bounces_today: number;
  unsubscribes: number;
  suppressed_addresses: number;
  paused_accounts: number;
  paused_campaigns: number;
  provider_errors: number;
  bounce_rate: number;
  thresholds: { spam_rate_warning: number; spam_rate_critical: number; note: string };
}

export interface AppSettings {
  sender_name: string;
  sender_title: string;
  sender_company: string;
  sender_website: string;
  sender_email: string;
  company_postal_address: string;
  include_opt_out_line: boolean;
  opt_out_text: string;
  default_recipient_type: "auto" | RecipientTypeKey;
  ai_extra_instructions: string;
  ai_max_words: number;
  default_dry_run: boolean;
  max_emails_per_run: number;
  /** 0 = off. Hard cap on real sends per day across every account. */
  global_daily_limit: number;
  /** 0 = off. Hard cap on real sends per day for a single campaign. */
  campaign_daily_limit: number;
  /** Public base URL used in one-click unsubscribe links. */
  unsubscribe_base_url: string;
  block_previously_contacted: boolean;
  auto_approve_drafts: boolean;
  warmup_test_recipients: string[];
}

export interface SettingsResponse {
  settings: AppSettings;
  env_defaults: Record<string, string | number | boolean>;
  identity: { name: string; title: string; company: string; website: string; email: string };
  footer_preview: string;
}

// ---------------------------------------------------------------
// Website-Based Smart Outreach and Manual Email Generator
// ---------------------------------------------------------------

export type RelevanceDecision = "relevant" | "not_relevant" | "insufficient_information";

export interface WebsiteAnalysis {
  business_identity: { business_name: string; industry: string; business_model: string; location: string; website_status: string };
  business_understanding: { description: string; main_services: string[]; target_customers: string[]; service_area: string[] };
  digital_presence: { website_url: string; website_features: string[]; customer_interaction_features: string[]; observed_limitations: string[] };
  technology_research: { observable_processes: string[]; potential_technology_opportunities: string[]; unknown_information: string[] };
  evidence: { finding?: string; quote?: string; source: string; url?: string; evidence_type?: "verified_fact" | "reasonable_possibility" }[];
  research_quality: { confidence: "high" | "medium" | "low"; missing_information: string[]; research_complete: boolean };
  // Legacy-only fields retained to render historical draft snapshots.
  decision?: RelevanceDecision;
  override?: { decision: "relevant" | "not_relevant"; note: string; at: string; by: string };
  prospect_assessment?: WebsiteIntelligence["prospect_assessment"];
  manual_override?: WebsiteIntelligence["manual_override"];
  site?: WebsiteSite;
  research?: Pick<WebsiteAnalysis, "evidence" | "business_identity" | "business_understanding">;
}

export interface WebsiteSite {
    url: string;
    final_url: string;
    reachable: boolean;
    fetch_error: string;
    pages: { url: string; title: string }[];
    failed_pages: { url: string; error: string }[];
    text_chars: number;
    contacts: { emails: string[]; phones: string[] };
}

export interface WebsiteIntelligence {
  version: number;
  opportunities?: {
    website_digital?: { assessment_status: string; opportunities: Array<{ opportunity: string; basis: string; evidence: Array<{ finding: string; evidence_type: string; source?: string }> }> };
    automation?: { assessment_status: string; opportunities: Array<{ opportunity: string; basis: string; evidence: Array<{ finding: string; evidence_type: string; source?: string }> }> };
  } | null;
  prospect_assessment?: {
    prospect_suitability: "suitable" | "not_suitable" | "needs_review";
    suitability_score: number;
    rationale: string;
    opportunity_assessments: Array<{ opportunity_type: string; score: number; rationale: string; evidence: unknown[] }>;
    selected_services: Array<{ service_id: string; reason: string; supporting_opportunities: string[] }>;
    unknowns: string[];
    decision_evidence: Array<{ finding: string; source: string; evidence_type: string }>;
    research_complete: boolean;
  } | null;
  stages: Record<string, { status: string; attempts?: number; error?: string }>;
  status: string;
  error?: string;
  manual_override?: { decision: "relevant" | "not_relevant"; note: string; at: string; by: string } | null;
}

export interface WebsiteResult {
  lead: Lead;
  analysis: WebsiteAnalysis;
  intelligence: WebsiteIntelligence;
  site: WebsiteSite;
  analyzed_at: string;
  open_draft: { id: number; status: DraftStatus } | null;
}

export interface WebsiteBatchRow {
  url: string;
  status: "ok" | "error" | "duplicate" | "QUALIFIED" | "NO_EMAIL" | "REJECTED" | "REVIEW" | "FAILED";
  error?: string;
  lead?: Lead;
  analysis?: WebsiteAnalysis;
  intelligence?: WebsiteIntelligence;
  site?: WebsiteSite;
  open_draft?: { id: number; status: DraftStatus } | null;
}

export interface WebsiteBatchResult {
  results: WebsiteBatchRow[];
  total: number;
  relevant?: number;
  qualified?: number;
  no_email?: number;
  failed?: number;
  batch_id?: string;
  id?: string;
  type?: "website_batch" | string;
  status?: "queued" | "running" | "succeeded" | "failed";
  progress?: { current: number; total: number; message: string };
  result?: WebsiteBatchResult;
  error?: string | null;
  params?: { batch_id?: string; urls?: string[]; source?: string };
}

export interface WebsiteDraftBatchResult {
  results: { lead_id: number; status: "created" | "existing" | "skipped"; draft?: Draft; reason?: string }[];
  created: number;
  existing: number;
  skipped: number;
}

export interface WebsiteRecent {
  lead_id: number;
  business_name: string;
  website: string;
  email: string;
  decision: "suitable" | "not_suitable" | "needs_review";
  effective_decision: "suitable" | "not_suitable" | "needs_review";
  overridden: boolean;
  recommended_service: string;
  stage_status?: string;
  analyzed_at: string;
  email_sent: number;
  open_draft: { id: number; status: DraftStatus } | null;
}

export interface ServiceOption {
  id: string;
  category: string;
  summary: string;
  prospect_types: string[];
}

export interface EmailOptions {
  services: ServiceOption[];
  tones: { key: string; label: string; description: string }[];
  purposes: { key: string; description: string }[];
}

export interface DraftResult {
  draft: Draft;
  /** True when an open draft for this company/address already existed. */
  existing: boolean;
}

// ---------------------------------------------------------------
// Custom CRM Part-II — analytics, calendar archive, reports
// ---------------------------------------------------------------

export interface CrmPeriod {
  from: string | null;
  to: string | null;
  label: string;
  days: number | null;
}

/** Sent / failed / bounce / spam counts plus the derived rates (percentages). */
export interface CrmMetrics {
  sent: number;
  dry_run: number;
  failed: number;
  attempted: number;
  bounces: number;
  spam_reports: number;
  bounce_rate: number;
  spam_rate: number;
  failure_rate: number;
  deliverability: number;
}

export interface CrmThresholds {
  spam_rate_warning: number;
  spam_rate_critical: number;
  bounce_rate_warning: number;
  bounce_rate_critical: number;
  note: string;
}

export interface CrmOverview {
  period: CrmPeriod;
  totals: {
    campaigns_total: number;
    campaigns_active: number;
    leads_total: number;
    leads_emailed: number;
    unsubscribes: number;
  };
  rates: {
    bounce_rate: number;
    spam_rate: number;
    failure_rate: number;
    deliverability: number;
  };
  period_metrics: CrmMetrics;
  today: CrmMetrics & { date: string; campaigns: number };
  active_24h: number;
  thresholds: CrmThresholds;
  generated_at: string;
}

export type CrmTone = "good" | "warn" | "bad";
export type CrmStatus = "healthy" | "warning" | "critical" | "inactive";

export interface CrmCampaign {
  campaign_id: string;
  name: string;
  kind: CampaignKind;
  proposal_category: string;
  sent: number;
  dry_run: number;
  failed: number;
  attempted: number;
  bounces: number;
  spam_reports: number;
  unsubscribes: number;
  bounce_rate: number;
  spam_rate: number;
  failure_rate: number;
  deliverability: number;
  spam_tone: CrmTone;
  bounce_tone: CrmTone;
  status: CrmStatus;
  first_sent_at: string | null;
  last_sent_at: string | null;
  paused: boolean;
  pause_reason: string;
}

export interface CrmActive {
  since: string;
  hours: number;
  campaigns: CrmCampaign[];
  summary: {
    campaigns: number;
    sent: number;
    failed: number;
    dry_run: number;
    bounces: number;
    spam_reports: number;
    bounce_rate: number;
    spam_rate: number;
  };
}

export interface CrmCalendarDay {
  date: string;
  sent: number;
  dry_run: number;
  failed: number;
  attempted: number;
  bounces: number;
  spam_reports: number;
  campaigns: number;
  campaign_ids: string[];
  bounce_rate: number;
  spam_rate: number;
  status: CrmStatus;
}

export interface CrmCalendar {
  year: number;
  month: number;
  month_label: string;
  /** Monday = 0, matching the calendar grid. */
  first_weekday: number;
  days_in_month: number;
  days: CrmCalendarDay[];
  summary: {
    active_days: number;
    sent: number;
    failed: number;
    bounces: number;
    spam_reports: number;
  };
}

export interface CrmDayDetail {
  date: string;
  totals: CrmMetrics & { unsubscribes: number };
  campaigns: CrmCampaign[];
  log: EmailLogRow[];
}

export interface CrmTrendDay {
  date: string;
  label: string;
  sent: number;
  dry_run: number;
  failed: number;
  bounces: number;
  spam_reports: number;
  bounce_rate: number;
  spam_rate: number;
}

export interface CrmTrend {
  from: string;
  to: string;
  days: CrmTrendDay[];
  totals: { sent: number; failed: number; bounces: number; spam_reports: number };
}

export interface CrmReport {
  id: number;
  name: string;
  period_from: string | null;
  period_to: string | null;
  snapshot: { overview: CrmOverview; campaigns: CrmCampaign[] };
  created_at: string;
}

export interface SpamReport {
  id: number;
  email: string;
  campaign_id: string;
  lead_id: number | null;
  source: string;
  note: string;
  created_at: string;
}
