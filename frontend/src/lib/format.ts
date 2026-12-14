import type { Lead } from "./types";

export function parseAiAnalysis(value: Lead["ai_analysis"]): Record<string, unknown> | null {
  if (!value) return null;
  if (typeof value === "object") return value as Record<string, unknown>;
  try {
    const parsed = JSON.parse(value);
    return parsed && typeof parsed === "object" ? parsed : { value: parsed };
  } catch {
    return { text: value };
  }
}

export function display(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  const date = d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  const time = d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", hour12: true });
  return `${date} · ${time}`;
}

export function websiteHref(url: string): string {
  if (!url) return "";
  return /^https?:\/\//i.test(url) ? url : `https://${url}`;
}

export function titleCase(key: string): string {
  return key
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

/**
 * Mirrors the backend get_sendable() rules so the UI can explain WHY a lead
 * is or isn't eligible. The backend remains the source of truth: the send
 * endpoint always re-selects leads with get_sendable().
 */
export function sendEligibility(lead: Lead): { eligible: boolean; reasons: string[] } {
  const reasons: string[] = [];
  if (!String(lead.email || "").trim()) reasons.push("No email address");
  if (!["VALID", "VERIFIED"].includes(String(lead.email_status || "UNKNOWN").toUpperCase()))
    reasons.push(`Email status is ${lead.email_status || "UNKNOWN"} (needs VALID or VERIFIED)`);
  if (!["QUALIFIED", "READY"].includes(String(lead.lead_status || "NEW").toUpperCase()))
    reasons.push(`Lead status is ${lead.lead_status || "NEW"} (needs QUALIFIED or READY)`);
  if (Number(lead.email_sent || 0) !== 0) reasons.push("Already emailed");
  return { eligible: reasons.length === 0, reasons };
}
