"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import type { Lead } from "@/lib/types";
import { Button } from "@/components/ui";

const MapCanvas = dynamic(() => import("./business-discovery-map-canvas"), {
  ssr: false,
  loading: () => <div className="flex h-full min-h-[420px] items-center justify-center bg-slate-100 text-sm text-slate-600">Preparing interactive map…</div>,
});

type Props = {
  leads: Lead[];
  keyword: string;
  location: string;
  busy?: boolean;
  onSelectLead?: (lead: Lead) => void;
};

function coords(lead: Lead): [number, number] | null {
  if (lead.search_latitude == null || lead.search_longitude == null) return null;
  const lat = Number(lead.search_latitude);
  const lng = Number(lead.search_longitude);
  return Number.isFinite(lat) && Number.isFinite(lng) && lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180
    ? [lat, lng]
    : null;
}

function missingReason(lead: Lead) {
  if (lead.coordinate_diagnostic === "invalid") return "Provider returned invalid coordinates";
  if (lead.coordinate_diagnostic === "missing") return "Provider did not return coordinates";
  return "No coordinates in search result";
}

function status(lead: Lead) {
  const category = String(lead.website_email_section || "DISCARDED_NO_WEBSITE_EMAIL").toUpperCase();
  if (category === "WITH_WEBSITE_EMAIL") return { label: "Businesses With Websites", dot: "bg-emerald-600", text: "text-emerald-800" };
  if (category === "WITHOUT_WEBSITE_EMAIL") return { label: "Businesses Without Websites", dot: "bg-sky-600", text: "text-sky-800" };
  if (category === "WEBSITE_ONLY") return { label: "Website Only", dot: "bg-amber-500", text: "text-amber-800" };
  return { label: "Discarded", dot: "bg-slate-400", text: "text-slate-600" };
}

export default function BusinessDiscoveryMap({ leads, keyword, location, busy = false, onSelectLead }: Props) {
  const [selectedId, setSelectedId] = useState<string | number | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const mapped = useMemo(() => leads.map((lead, index) => ({ lead, point: coords(lead), key: lead.id ?? `${lead.business_name}-${index}` })), [leads]);
  const selected = mapped.find((item) => item.key === selectedId) || null;
  const mappedCount = mapped.filter((item) => item.point).length;

  useEffect(() => {
    if (selectedId != null && listRef.current) {
      listRef.current.querySelector<HTMLElement>(`[data-map-result="${CSS.escape(String(selectedId))}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }, [selectedId]);

  if (!leads.length && !busy) {
    return (
      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-card" data-testid="business-discovery-map">
        <div className="flex h-36 flex-col items-center justify-center bg-slate-50 px-6 text-center text-sm text-slate-600">
          <span className="font-semibold text-slate-900">No businesses found</span>
          <span className="mt-1 text-xs text-slate-500">Try a broader keyword or surrounding location.</span>
        </div>
      </section>
    );
  }

  return (
    <section className="business-discovery-map-frame" data-testid="business-discovery-map">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 bg-white px-5 py-3.5 text-slate-900">
        <div className="min-w-0">
          <p className="text-[10px] font-bold uppercase tracking-[.16em] text-slate-500">Business discovery</p>
          <h2 className="mt-1 truncate text-base font-semibold text-slate-900">{keyword || "Search results"} <span className="font-normal text-slate-500">in {location}</span></h2>
          <p className="mt-1 text-xs text-slate-500">{leads.length} results · {mappedCount} mapped · {leads.length - mappedCount} without coordinates</p>
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] text-slate-700 shadow-sm" aria-label="ONEXA lead category legend">
          {[{ label: "Businesses With Websites", dot: "bg-emerald-600" }, { label: "Businesses Without Websites", dot: "bg-sky-600" }, { label: "Website Only", dot: "bg-amber-500" }, { label: "Discarded", dot: "bg-slate-400" }].map((item) => (
            <span key={item.label} className="inline-flex items-center gap-1.5"><i className={`h-2 w-2 rounded-full ${item.dot}`} />{item.label}</span>
          ))}
        </div>
      </div>

      {busy && <div className="flex items-center gap-3 border-b border-sky-100 bg-sky-50 px-5 py-3 text-sm text-sky-900" role="status"><span className="h-4 w-4 animate-spin rounded-full border-2 border-sky-200 border-t-sky-700" />Searching and categorizing businesses…</div>}

      <div className="business-discovery-map-grid">
        <div className="business-discovery-map-canvas">
          <MapCanvas items={mapped} selectedKey={selectedId} onSelect={setSelectedId} searchLocation={location} onSeeResults={() => listRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" })} />
          <div className="pointer-events-none absolute bottom-3 left-3 rounded-md border border-white/70 bg-white/90 px-2.5 py-1.5 text-[10px] text-slate-600 shadow-sm">© OpenStreetMap contributors</div>
          {mappedCount === 0 && leads.length > 0 && <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-6"><div className="rounded-xl border border-slate-200 bg-white/95 px-5 py-4 text-center text-sm text-slate-800 shadow-lg">No businesses in this result set have valid coordinates.<p className="mt-1 text-xs text-slate-500">They remain available in the results list.</p></div></div>}
        </div>

        <aside ref={listRef} id="business-results-list" className="overflow-y-auto bg-white" aria-label="Synchronized business results">
          <div className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-100 bg-white/95 px-4 py-3 backdrop-blur">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-600">Businesses</span>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700">{leads.length}</span>
          </div>
          {leads.length === 0 ? (
            <div className="p-5 text-sm text-slate-400">{busy ? "Waiting for search results…" : "No businesses found. Try a broader keyword or location."}</div>
          ) : (
            <div className="divide-y divide-slate-100">
              {mapped.map(({ lead, point, key }) => {
                const state = status(lead);
                const active = selectedId === key;
                return (
                  <button key={key} type="button" data-map-result={key} onClick={() => { setSelectedId(key); onSelectLead?.(lead); }} className={`block w-full border-l-2 px-4 py-3 text-left transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-inset focus-visible:outline-sky-700 ${active ? "border-sky-700 bg-sky-50" : "border-transparent hover:bg-slate-50"}`}>
                    <div className="flex items-start gap-3">
                      <span className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ring-4 ring-slate-100 ${state.dot}`} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-semibold text-slate-900">{lead.business_name || "Unnamed business"}</span>
                        <span className="mt-1 block truncate text-xs text-slate-500">{lead.address || [lead.city, lead.state].filter(Boolean).join(", ") || "Address unavailable"}</span>
                        <span className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[10px]">
                          <span className={state.text}>
                            {state.label}
                          </span>
                          {lead.industry && <span className="truncate text-slate-500">· {lead.industry}</span>}
                          {!point && <span className="text-slate-500">· {missingReason(lead)}</span>}
                        </span>
                      </span>
                      {point && <span className="text-slate-500" aria-label="Mapped">⌖</span>}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </aside>
      </div>

      {selected && (
        <div className="border-t border-slate-100 bg-white px-5 py-4 text-slate-900" data-testid="map-business-detail">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="text-xs font-medium uppercase tracking-wider text-slate-500">Selected business</p>
              <h3 className="mt-1 text-base font-semibold">{selected.lead.business_name}</h3>
              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
                <span>{selected.lead.address || "Address unavailable"}</span>
                {selected.lead.phone && <a className="hover:text-sky-800" href={`tel:${selected.lead.phone}`}>{selected.lead.phone}</a>}
                {selected.lead.website && <a className="text-sky-800 hover:text-sky-900" href={/^https?:\/\//i.test(selected.lead.website) ? selected.lead.website : `https://${selected.lead.website}`} target="_blank" rel="noreferrer">Website ↗</a>}
                <span>{selected.lead.industry || "Category unavailable"}</span>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <span className={`rounded-full bg-slate-100 px-2.5 py-1 text-xs ${status(selected.lead).text}`}>{status(selected.lead).label}</span>
              <Button type="button" variant="secondary" onClick={() => onSelectLead?.(selected.lead)}>Open lead details</Button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
