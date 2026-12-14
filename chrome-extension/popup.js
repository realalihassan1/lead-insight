const $ = (id) => document.getElementById(id);
let lastPayload = null;

chrome.tabs.query({ active: true, currentWindow: true }).then(([tab]) => {
  const target = $("active-tab");
  if (!tab?.url || !/^https?:/.test(tab.url)) {
    target.textContent = "This browser page cannot be inspected. Switch to a regular public website tab.";
  } else {
    try { target.textContent = `Active page: ${new URL(tab.url).hostname}`; }
    catch { target.textContent = "Active tab URL is unavailable."; }
  }
}).catch(() => { $("active-tab").textContent = "Cannot read active tab information."; });

// executeScript serializes this function into the page's isolated world; keep
// every helper/data table inside it (closures from popup.js are not available).
function inspectPage() {
  const social = ["facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com", "youtube.com", "youtu.be", "pinterest.com", "tiktok.com", "threads.net"];
  const directoryHosts = ["aiachicago.org", "aia.org", "architizer.com", "yelp.com", "yellowpages.com", "bbb.org", "angi.com", "houzz.com"];
  const hostIs = (host, base) => host === base || host.endsWith(`.${base}`);
  const normalizeHomepage = (raw, pageHost) => {
    try {
      const parsed = new URL(raw);
      if (!/^https?:$/.test(parsed.protocol) || parsed.username || parsed.password || parsed.port && !["80", "443"].includes(parsed.port)) return null;
      const host = parsed.hostname.toLowerCase().replace(/^www\./, "");
      if (!host.includes(".") || host === "localhost" || host.endsWith(".local")) return null;
      if (hostIs(host, pageHost) || social.some(base => hostIs(host, base))) return { reason: "social_or_directory_host" };
      if (directoryHosts.some(base => hostIs(host, base))) return { reason: "directory_platform" };
      // View Website links may point to deep links or tracking redirects; the
      // user's requested output is the firm's domain homepage, so normalize
      // only after selecting a link associated with a firm card.
      return { url: `https://${host}/`, host };
    } catch { return { reason: "invalid_url" }; }
  };
  const host = location.hostname.toLowerCase().replace(/^www\./, "");
  const isWebsiteLabel = anchor => {
    const label = [anchor.innerText, anchor.getAttribute("aria-label"), anchor.title].filter(Boolean).join(" ").trim();
    return /\b(website|web site)\b/i.test(label) && (!label || /\b(view|visit|official|company)?\s*(the\s+)?(website|web site)\b/i.test(label));
  };
  const externalTarget = raw => {
    try {
      const candidate = new URL(raw, location.href);
      if (!hostIs(candidate.hostname.toLowerCase().replace(/^www\./, ""), host)) return candidate.href;
      for (const key of ["url", "u", "target", "website", "redirect", "destination"]) {
        const target = candidate.searchParams.get(key);
        if (target && /^https?:\/\//i.test(target)) return target;
      }
    } catch { /* rejected by URL normalization below */ }
    return raw;
  };
  const seen = new Set();
  const urls = [];
  const excluded = {};
  let duplicates = 0;
  const countExcluded = reason => { excluded[reason] = (excluded[reason] || 0) + 1; };

  // Scope extraction to repeated listing cards around explicit website links.
  // Site-specific DOM variants are handled by semantic labels and common card
  // containers, not a page-wide scan of navigation/footer links.
  const websiteAnchors = [...document.querySelectorAll("a[href]")].filter(isWebsiteLabel);
  const containers = new Set();
  for (const anchor of websiteAnchors) {
    let node = anchor.parentElement;
    let card = null;
    for (let depth = 0; node && depth < 8 && node !== document.body; depth++, node = node.parentElement) {
      const text = (node.innerText || "").trim();
      const links = node.querySelectorAll?.("a[href]").length || 0;
      const hasHeading = !!node.querySelector?.("h1,h2,h3,h4,[role=heading],.listing-title,.card-title");
      const repeated = /\b(profile|listing|firm|architect|member|result)\b/i.test(`${node.className || ""} ${node.getAttribute?.("class") || ""}`);
      if ((hasHeading || repeated) && links <= 35 && text.length < 6000) { card = node; break; }
    }
    if (!card) { countExcluded("website_link_without_listing_card"); continue; }
    containers.add(card);
    const href = anchor.href;
    const candidate = normalizeHomepage(externalTarget(href), host);
    if (!candidate.url) { countExcluded(candidate.reason); continue; }
    if (seen.has(candidate.host)) { duplicates++; continue; }
    seen.add(candidate.host);
    urls.push(candidate.url);
  }

  // If the page has no explicitly labelled website link, do not fall back to
  // broad anchor collection: that is how nav, sponsor and platform URLs leak in.
  const summary = {
    pageUrl: location.href,
    pageHost: host,
    title: document.title,
    listingCardsFound: containers.size,
    websiteLinksFound: websiteAnchors.length,
    urls,
    duplicates,
    excluded,
    excludedCount: Object.values(excluded).reduce((sum, count) => sum + count, 0),
  };
  console.info("[Onexa directory extraction]", JSON.stringify({
    firmListingsFound: summary.listingCardsFound,
    websiteLinksFound: summary.websiteLinksFound,
    homepagesExtracted: summary.urls.length,
    duplicatesRemoved: summary.duplicates,
    linksExcluded: summary.excludedCount,
    excludedReasons: summary.excluded,
  }));
  return summary;
}

$("collect").addEventListener("click", async () => {
  const button = $("collect");
  button.disabled = true;
  $("status").textContent = "Inspecting visible links on the active tab…";
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id || !/^https?:/.test(tab.url || "")) {
      throw new Error("Chrome blocks extensions on this browser page. Open a normal public http:// or https:// directory results page and try again.");
    }
    let injection;
    try {
      injection = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: inspectPage });
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      if (/permission|cannot access|not allowed|host permission/i.test(message)) {
        throw new Error("Chrome did not grant access to this tab. Close the popup, click the extension while on the directory page, then retry. Check that the page is not chrome://, a Chrome Web Store page, or a protected browser page.");
      }
      throw new Error(`Could not inspect this page: ${message}`);
    }
    const execution = injection?.[0];
    if (execution?.error) throw new Error(`The page blocked extraction: ${execution.error.message || "script execution error"}`);
    const result = execution?.result;
    if (!result || !Array.isArray(result.urls)) throw new Error("The page script returned no result. Reload the directory page and try again.");
    lastPayload = {
      source: "onexa-chrome-extension",
      version: 1,
      sourceHost: result.pageHost,
      sourceUrl: result.pageUrl,
      pageTitle: result.title,
      sourceStatus: "unverified",
      urls: result.urls,
      duplicatesRemoved: result.duplicates,
      excludedCount: result.excludedCount,
      excludedReasons: result.excluded,
      listingCardsFound: result.listingCardsFound,
      websiteLinksFound: result.websiteLinksFound,
    };
    $("eligible").textContent = String(result.urls.length);
    $("duplicates").textContent = String(result.duplicates);
    $("rejected").textContent = String(result.excludedCount);
    $("cards").textContent = String(result.listingCardsFound);
    $("results").replaceChildren(...result.urls.slice(0, 80).map(url => {
      const li = document.createElement("li"); li.textContent = url; return li;
    }));
    const reasons = Object.entries(result.excluded);
    $("exclusion-details").hidden = reasons.length === 0;
    $("exclusion-reasons").replaceChildren(...reasons.map(([reason, count]) => {
      const li = document.createElement("li"); li.textContent = `${reason.replaceAll("_", " ")}: ${count}`; return li;
    }));
    $("summary").hidden = false;
    $("status").textContent = result.urls.length
      ? `Found ${result.listingCardsFound} firm cards; extracted ${result.urls.length} homepage(s), removed ${result.duplicates} duplicate(s), excluded ${result.excludedCount}.`
      : `Found ${result.listingCardsFound} firm cards and ${result.websiteLinksFound} website link(s), but no eligible firm homepages. Exclusions: ${JSON.stringify(result.excluded)}.`;
  } catch (error) {
    lastPayload = null;
    $("summary").hidden = true;
    $("status").textContent = error instanceof Error ? error.message : "Extraction failed.";
  } finally { button.disabled = false; }
});

$("copy").addEventListener("click", async () => {
  if (!lastPayload) return;
  try {
    await navigator.clipboard.writeText(lastPayload.urls.join("\n"));
    $("status").textContent = lastPayload.urls.length
      ? `Copied ${lastPayload.urls.length} website URL(s). Paste them directly into the Onexa URL field.`
      : "There are no website URLs to copy.";
  } catch {
    $("status").textContent = "Clipboard access failed. Copy the listed URLs and paste them into Onexa manually.";
  }
});
