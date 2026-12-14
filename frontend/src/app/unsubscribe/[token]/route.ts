// Branded unsubscribe endpoint.
//
// Recipients click "Unsubscribe here" in an email, which points at
// {unsubscribe_base_url}/unsubscribe/<token> — the web app's own domain, never
// the API host. This route performs the opt-out by calling the existing
// backend endpoint (POST /api/unsubscribe/<token>) and returns a branded page.
//
// GET  -> human-facing branded page (also performs the opt-out)
// POST -> RFC 8058 one-click target used by mailbox providers
//
// The backend stays the single source of truth: it maps the token to the
// recipient, adds them to the suppression list and cancels open drafts.

import { NextRequest } from "next/server";

const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

async function optOut(token: string): Promise<boolean> {
  try {
    const res = await fetch(
      `${API_BASE_URL}/api/unsubscribe/${encodeURIComponent(token)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
      },
    );
    return res.ok;
  } catch {
    return false;
  }
}

function page(ok: boolean): string {
  const title = ok ? "You have been unsubscribed" : "This link is not valid";
  const message = ok
    ? "You have been added to our do-not-email list and will not receive further marketing emails from us."
    : "This unsubscribe link is unknown or has expired. If you keep receiving emails, reply to any of them and we will remove you.";
  const accent = ok ? "#2f9e52" : "#dc3340";
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>${title}</title></head>
<body style="margin:0;padding:0;background:#f4f6fa;">
<div style="max-width:520px;margin:0 auto;padding:64px 20px;">
  <div style="font-family:Inter,Segoe UI,Roboto,Helvetica,Arial,sans-serif;font-weight:700;
              font-size:20px;letter-spacing:.02em;color:#0d2440;margin-bottom:24px;">
    ONEXA Insight
  </div>
  <div style="background:#ffffff;border:1px solid #d9e4f1;border-radius:14px;
              box-shadow:0 1px 2px rgba(13,36,64,.04),0 4px 16px -4px rgba(13,36,64,.08);
              padding:32px 28px;font-family:Inter,Segoe UI,Roboto,Helvetica,Arial,sans-serif;">
    <div style="width:40px;height:4px;border-radius:2px;background:${accent};margin-bottom:20px;"></div>
    <h1 style="margin:0 0 12px;font-size:20px;line-height:1.3;color:#0d2440;">${title}</h1>
    <p style="margin:0;font-size:15px;line-height:1.65;color:#35619b;">${message}</p>
  </div>
  <p style="margin:20px 2px 0;font-size:12px;line-height:1.6;color:#88a7cf;
            font-family:Inter,Segoe UI,Roboto,Helvetica,Arial,sans-serif;">
    This page confirms your email preference. No further action is needed.
  </p>
</div>
</body></html>`;
}

export const dynamic = "force-dynamic";

export async function GET(
  _req: NextRequest,
  { params }: { params: Promise<{ token: string }> },
) {
  const { token } = await params;
  const ok = await optOut(token);
  return new Response(page(ok), {
    status: ok ? 200 : 404,
    headers: { "Content-Type": "text/html; charset=utf-8" },
  });
}

export async function POST(
  _req: NextRequest,
  { params }: { params: Promise<{ token: string }> },
) {
  const { token } = await params;
  const ok = await optOut(token);
  return new Response(JSON.stringify({ ok }), {
    status: ok ? 200 : 404,
    headers: { "Content-Type": "application/json" },
  });
}
