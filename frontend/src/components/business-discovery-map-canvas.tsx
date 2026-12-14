"use client";

import { useEffect, useMemo } from "react";
import { MapContainer, Marker, TileLayer, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import type { Lead } from "@/lib/types";
import "leaflet/dist/leaflet.css";

type Item = { lead: Lead; point: [number, number] | null; key: string | number };
type Props = { items: Item[]; selectedKey: string | number | null; onSelect: (key: string | number) => void; searchLocation: string; onSeeResults?: () => void };

function markerColor(category: string | null | undefined) {
  const value = String(category || "DISCARDED_NO_WEBSITE_EMAIL").toUpperCase();
  if (value === "WITH_WEBSITE_EMAIL") return "#059669";
  if (value === "WITHOUT_WEBSITE_EMAIL") return "#0284c7";
  if (value === "WEBSITE_ONLY") return "#f59e0b";
  return "#64748b";
}

function Recenter({ points, resetKey }: { points: [number, number][]; resetKey: string }) {
  const map = useMap();
  const fitPoints = useMemo(() => points, [points]);
  useEffect(() => {
    if (!fitPoints.length) return;
    if (fitPoints.length === 1) map.setView(fitPoints[0], 13, { animate: true });
    else map.fitBounds(L.latLngBounds(fitPoints), { padding: [40, 40], maxZoom: 13, animate: true });
  }, [fitPoints, map, resetKey]);
  return null;
}

function MapControls({ points, onSeeResults }: { points: [number, number][]; onSeeResults: () => void }) {
  const map = useMap();
  const reset = () => {
    if (!points.length) return;
    if (points.length === 1) map.flyTo(points[0], 13, { duration: 0.6 });
    else map.flyToBounds(L.latLngBounds(points), { padding: [40, 40], maxZoom: 13, duration: 0.6 });
  };
  return <>
    <div className="onexa-map-controls" role="group" aria-label="Map controls">
      <button type="button" onClick={() => map.zoomIn()} aria-label="Zoom in" title="Zoom in">+</button>
      <button type="button" onClick={() => map.zoomOut()} aria-label="Zoom out" title="Zoom out">−</button>
      <span className="onexa-map-control-divider" />
      <button type="button" className="onexa-fit-map" onClick={reset} disabled={!points.length} aria-label="Fit map to search results" title="Fit map to search results">⌖ <span>Fit</span></button>
    </div>
    <button type="button" className="onexa-see-results" onClick={onSeeResults}>See results <span aria-hidden="true">↓</span></button>
  </>;
}

function FocusSelected({ item }: { item: Item | null }) {
  const map = useMap();
  useEffect(() => {
    if (item?.point) map.flyTo(item.point, Math.max(map.getZoom(), 14), { duration: 0.55 });
  }, [item, map]);
  return null;
}

export default function BusinessDiscoveryMapCanvas({ items, selectedKey, onSelect, searchLocation, onSeeResults = () => undefined }: Props) {
  const points = useMemo(() => items.flatMap((item) => item.point ? [item.point] : []), [items]);
  const center: [number, number] = points[0] || [39.5, -98.35];
  const resetKey = `${searchLocation}:${points.length}:${items.map((item) => item.key).join(",")}`;

  return (
    <>
      <MapContainer center={center} zoom={points.length ? 6 : 4} scrollWheelZoom zoomControl={false} className="onexa-leaflet-map" aria-label="Business results map">
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          maxZoom={19}
        />
        {points.length > 0 && <Recenter points={points} resetKey={resetKey} />}
        <MapControls points={points} onSeeResults={onSeeResults} />
        <FocusSelected item={items.find((item) => item.key === selectedKey) || null} />
        {items.map(({ lead, point, key }, index) => point && (
          <Marker key={key} position={point} icon={L.divIcon({
            className: `onexa-pin-icon onexa-pin-${index % 8}`,
            iconSize: [30, 38],
            iconAnchor: [15, 36],
            tooltipAnchor: [0, -32],
            html: `<span class="onexa-pin ${selectedKey === key ? "is-selected" : ""}" style="--pin-color:${markerColor(lead.website_email_section)}"><svg viewBox="0 0 28 36" aria-hidden="true"><path d="M14 1C6.8 1 1 6.8 1 14c0 9 13 21 13 21s13-12 13-21C27 6.8 21.2 1 14 1Z"/><circle cx="14" cy="14" r="5.2"/></svg></span>`,
          })} eventHandlers={{ click: () => onSelect(key) }}>
            <Tooltip direction="top" offset={[0, -8]} opacity={1}>
              <strong>{lead.business_name || "Business"}</strong><br />
              {lead.business_lead_type || "DISCARDED"}{lead.industry ? ` · ${lead.industry}` : ""}
            </Tooltip>
          </Marker>
        ))}
      </MapContainer>
      <style jsx global>{`
        .onexa-leaflet-map { position:relative; width:100%; height:100%; min-height:360px; background:#e9eef3; }
        .onexa-leaflet-map .leaflet-control-attribution { color:#52677f; background:rgba(255,255,255,.82); }
        .onexa-leaflet-map .leaflet-control-attribution a { color:#234c73; }
        .onexa-leaflet-map .leaflet-tooltip { color:#172b45; background:#fff; border:1px solid #dbe3ed; box-shadow:0 4px 14px rgba(15,35,62,.16); }
        .onexa-leaflet-map .leaflet-tooltip-top:before { border-top-color:#fff; }
        .onexa-leaflet-map .onexa-pin-icon { border:0; background:none; }
        .onexa-leaflet-map .onexa-pin { position:relative; display:block; width:30px; height:38px; transform-origin:50% 90%; animation:onexa-pin-in .35s cubic-bezier(.2,0,0,1) both; }
        .onexa-leaflet-map .onexa-pin-1 .onexa-pin { animation-delay:35ms; }
        .onexa-leaflet-map .onexa-pin-2 .onexa-pin { animation-delay:70ms; }
        .onexa-leaflet-map .onexa-pin-3 .onexa-pin { animation-delay:105ms; }
        .onexa-leaflet-map .onexa-pin-4 .onexa-pin { animation-delay:140ms; }
        .onexa-leaflet-map .onexa-pin-5 .onexa-pin { animation-delay:175ms; }
        .onexa-leaflet-map .onexa-pin-6 .onexa-pin { animation-delay:210ms; }
        .onexa-leaflet-map .onexa-pin-7 .onexa-pin { animation-delay:245ms; }
        .onexa-leaflet-map .onexa-pin svg { position:relative; z-index:1; width:100%; height:100%; overflow:visible; fill:var(--pin-color); stroke:#fff; stroke-width:1.5; filter:drop-shadow(0 2px 3px rgba(13,36,64,.35)); }
        .onexa-leaflet-map .onexa-pin svg circle { fill:#fff; stroke:none; }
        .onexa-leaflet-map .onexa-pin:after { position:absolute; inset:4px 2px 7px; border:2px solid var(--pin-color); border-radius:50%; content:""; opacity:0; animation:onexa-pin-glow 2.4s ease-out infinite; }
        .onexa-leaflet-map .onexa-pin:hover,.onexa-leaflet-map .onexa-pin.is-selected { transform:scale(1.16); filter:drop-shadow(0 0 5px var(--pin-color)); }
        @keyframes onexa-pin-in { from{opacity:0;transform:translateY(6px) scale(.6)} to{opacity:1;transform:translateY(0) scale(1)} }
        @keyframes onexa-pin-glow { 0%{transform:scale(.55);opacity:.45} 100%{transform:scale(1.8);opacity:0} }
        @media (prefers-reduced-motion:reduce) { .onexa-leaflet-map .onexa-pin,.onexa-leaflet-map .onexa-pin:after { animation:none;transition:none; } }
        .onexa-map-controls { position:absolute; z-index:800; top:14px; left:14px; display:flex; flex-direction:column; overflow:hidden; border:1px solid #dbe3ed; border-radius:11px; background:rgba(255,255,255,.96); box-shadow:0 5px 16px rgba(15,35,62,.15); }
        .onexa-map-controls button { display:flex; min-width:38px; height:38px; align-items:center; justify-content:center; gap:5px; border:0; color:#1b385a; background:transparent; font:600 20px/1 ui-sans-serif,system-ui; cursor:pointer; }
        .onexa-map-controls button:hover:not(:disabled) { color:#0b5790; background:#f0f6fb; }
        .onexa-map-controls button:focus-visible,.onexa-see-results:focus-visible { outline:3px solid rgba(20,86,145,.35); outline-offset:-3px; }
        .onexa-map-controls button:disabled { color:#9aa9b9; cursor:not-allowed; }
        .onexa-map-controls .onexa-fit-map { height:32px; font-size:14px; }
        .onexa-fit-map span { font-size:11px; }
        .onexa-map-control-divider { height:1px; margin-inline:7px; background:#e5eaf0; }
        .onexa-see-results { position:absolute; z-index:800; top:14px; right:14px; display:flex; align-items:center; gap:9px; padding:10px 14px; border:1px solid #dbe3ed; border-radius:11px; color:#173452; background:rgba(255,255,255,.96); box-shadow:0 5px 16px rgba(15,35,62,.15); font:650 12px/1.1 ui-sans-serif,system-ui; cursor:pointer; }
        .onexa-see-results:hover { background:#f0f6fb; }
      `}</style>
    </>
  );
}
