"""Area boundaries and geographic partitioning.

The selected area (city / district / county / ZIP / state) is resolved to a
WGS84 bounding box once, cached, and then split into smaller cells for the
providers. Boundary lookup uses one geocoder request per *area* (cached for
30 days); it is never used to discover businesses.

Bounding boxes are tuples (south, west, north, east).
"""

import math

import requests

from config.settings import settings
from discovery import cache

_geocoder_limiter = cache.RateLimiter(1.1)  # Nominatim policy: max 1 request/second
GEOCODE_TTL = 30 * 24 * 3600


COUNTRY_CODES = {"united states": "us", "canada": "ca", "united arab emirates": "ae", "pakistan": "pk"}
GOOD_CLASSES = {"boundary", "place"}


class Area:
    """A resolved search area.

    precision:
      "polygon"     - an administrative boundary polygon is available; results
                      are filtered with point-in-polygon.
      "bbox"        - only a bounding box is known (configured, or the
                      geocoder returned no polygon).
      "approximate" - a point (typically a ZIP / postal code centroid)
                      expanded by ZIP_FALLBACK_RADIUS_KM; not an exact boundary.
      "none"        - nothing could be resolved.
    """

    def __init__(self, bbox, label, source, polygon=None, precision=None, note="", matched_name=""):
        self.bbox = bbox
        self.label = label
        self.source = source
        self.polygon = polygon  # GeoJSON Polygon / MultiPolygon geometry
        self.precision = precision or ("polygon" if polygon else "bbox" if bbox else "none")
        self.note = note
        self.matched_name = matched_name

    def as_dict(self):
        return {"bbox": list(self.bbox) if self.bbox else None, "label": self.label, "source": self.source,
                "precision": self.precision, "note": self.note, "matched_name": self.matched_name,
                "has_polygon": bool(self.polygon)}

    def contains(self, lat, lon):
        """True if the point is inside the area (polygon if known, else bbox)."""
        if self.polygon:
            return point_in_geometry(lat, lon, self.polygon)
        if self.bbox:
            return contains(self.bbox, lat, lon)
        return True

    def intersects_cell(self, cell):
        """Conservative test used to skip search cells entirely outside the area."""
        if not self.polygon:
            return True
        s, w, n, e = cell
        ps, pw, pn, pe = self.bbox
        if s > pn or n < ps or w > pe or e < pw:
            return False
        for i in range(4):
            for j in range(4):
                if point_in_geometry(s + (n - s) * i / 3, w + (e - w) * j / 3, self.polygon):
                    return True
        for ring in _rings(self.polygon):
            for lon, lat in ring[:: max(1, len(ring) // 400)]:
                if s <= lat <= n and w <= lon <= e:
                    return True
        return False


def valid_bbox(bbox):
    try:
        s, w, n, e = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return False
    return -90 <= s < n <= 90 and -180 <= w < e <= 180


def _configured_bbox(country, state, county, city, zip_code):
    """Explicit SEARCH_AREA_BBOXES override (existing setting)."""
    table = settings.search_area_bboxes or {}
    for key in ("|".join([country, state, county, city, zip_code]), "|".join([country, state, county, city])):
        raw = table.get(key.lower())
        if raw:
            try:
                bbox = tuple(float(v) for v in raw.split(","))
            except ValueError:
                continue
            if len(bbox) == 4 and valid_bbox(bbox):
                return bbox
    return None


def _geocode_attempts(country, state, county, city, zip_code):
    """Structured geocoder queries, most specific first: (level, params)."""
    attempts = []
    base = {"country": country} if country else {}
    if state:
        base["state"] = state
    if zip_code:
        attempts.append(("postal code", {**base, "postalcode": zip_code}))
    if city:
        if county:
            attempts.append(("city", {**base, "county": county, "city": city}))
        attempts.append(("city", {**base, "city": city}))
    if county:
        attempts.append(("county", {**base, "county": county}))
    if state:
        attempts.append(("state", dict(base)))
    elif country:
        attempts.append(("country", {"country": country}))
    return attempts


def _choose(rows, country):
    """Pick the best geocoder row; returns (row, ambiguity_note)."""
    code = COUNTRY_CODES.get(str(country or "").strip().lower())
    candidates = [r for r in rows if not code or str((r.get("address") or {}).get("country_code", code)).lower() == code]
    if not candidates:
        return None, ""
    ranked = sorted(candidates, key=lambda r: (r.get("category") not in GOOD_CLASSES and r.get("class") not in GOOD_CLASSES,
                                               -float(r.get("importance") or 0)))
    best = ranked[0]
    names = {str(r.get("display_name") or "").split(",")[0].strip() for r in ranked[:5]
             if (r.get("category") in GOOD_CLASSES or r.get("class") in GOOD_CLASSES)}
    note = ""
    if len(ranked) > 1 and len(names) > 1:
        note = "Several places match this name; using " + str(best.get("display_name") or "") + "."
    return best, note


def _bbox_around(lat, lon, radius_km):
    dlat = radius_km / 111.32
    dlon = radius_km / (111.32 * max(0.05, math.cos(math.radians(lat))))
    return (lat - dlat, lon - dlon, lat + dlat, lon + dlon)


def resolve_area(country, state="", county="", city="", zip_code="", log=lambda *_: None):
    """Return an Area with the boundary of the most specific selection."""
    label = ", ".join(p for p in (zip_code, city, county, state, country) if p)
    configured = _configured_bbox(country, state, county, city, zip_code)
    if configured:
        return Area(configured, label, "configured", precision="bbox")
    if not settings.geocoder_enabled:
        return Area(None, label, "unavailable", note="Boundary lookup is disabled (GEOCODER_ENABLED=false).")

    for level, params in _geocode_attempts(country, state, county, city, zip_code):
        key = "geo2:" + "|".join(f"{k}={str(v).strip().lower()}" for k, v in sorted(params.items()))
        cached = cache.get(key, GEOCODE_TTL)
        if cached is None:
            try:
                _geocoder_limiter.wait()
                response = requests.get(
                    settings.geocoder_url,
                    params={**params, "format": "jsonv2", "limit": 5, "addressdetails": 1,
                            "polygon_geojson": 1, "polygon_threshold": 0.0005},
                    headers={"User-Agent": settings.user_agent, "Accept-Language": "en"},
                    timeout=20,
                )
                response.raise_for_status()
                rows = response.json() or []
            except Exception as exc:  # noqa: BLE001 - boundary lookup is best effort
                log(f"Area boundary lookup failed for the {level}: {exc}")
                continue
            best, note = _choose(rows, country)
            cached = {}
            if best:
                try:
                    south, north, west, east = (float(v) for v in best["boundingbox"])
                    geometry = best.get("geojson") or {}
                    cached = {
                        "bbox": [south, west, north, east],
                        "polygon": geometry if geometry.get("type") in ("Polygon", "MultiPolygon") else None,
                        "lat": float(best.get("lat")), "lon": float(best.get("lon")),
                        "name": best.get("display_name") or "", "type": best.get("type") or "", "note": note,
                    }
                except (KeyError, TypeError, ValueError):
                    cached = {}
            cache.put(key, cached)
        if not cached:
            continue
        bbox = tuple(cached["bbox"])
        polygon = cached.get("polygon")
        source = "geocoder"
        if not polygon:
            h, w = bbox_size_km(bbox) if valid_bbox(bbox) else (0, 0)
            if level == "postal code" or min(h, w) < 0.5:
                # Postal codes usually come back as a point: there is no
                # reliable public boundary. Use a documented radius instead.
                radius = settings.zip_fallback_radius_km
                bbox = _bbox_around(cached["lat"], cached["lon"], radius)
                return Area(bbox, label, source, precision="approximate", matched_name=cached.get("name", ""),
                            note=(f"No exact boundary is published for this {level}; searching within "
                                  f"{radius:g} km of its centre.") + (" " + cached["note"] if cached.get("note") else ""))
        if valid_bbox(bbox):
            return Area(bbox, label, source, polygon=polygon, matched_name=cached.get("name", ""),
                        note=cached.get("note", ""))
    return Area(None, label, "unresolved", note="The selected location could not be found by the boundary lookup.")


def _rings(geometry):
    if not geometry:
        return []
    if geometry.get("type") == "Polygon":
        return geometry.get("coordinates") or []
    if geometry.get("type") == "MultiPolygon":
        return [ring for poly in geometry.get("coordinates") or [] for ring in poly]
    return []


def _point_in_ring(lat, lon, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-15) + xi:
            inside = not inside
        j = i
    return inside


def point_in_geometry(lat, lon, geometry):
    """Point-in-polygon for GeoJSON Polygon / MultiPolygon (holes respected)."""
    polys = []
    if geometry.get("type") == "Polygon":
        polys = [geometry.get("coordinates") or []]
    elif geometry.get("type") == "MultiPolygon":
        polys = geometry.get("coordinates") or []
    for rings in polys:
        if rings and _point_in_ring(lat, lon, rings[0]) and not any(_point_in_ring(lat, lon, h) for h in rings[1:]):
            return True
    return False


def bbox_size_km(bbox):
    s, w, n, e = bbox
    mid = math.radians((s + n) / 2)
    return (n - s) * 111.32, (e - w) * 111.32 * max(0.05, math.cos(mid))


def split4(bbox, overlap_ratio=0.02):
    """Split a box into four quadrants that overlap slightly at the seams,
    so a business sitting exactly on a boundary is never missed. The
    resulting duplicates are removed by provider id during merging."""
    s, w, n, e = bbox
    lat_mid, lon_mid = (s + n) / 2, (w + e) / 2
    dlat, dlon = (n - s) * overlap_ratio, (e - w) * overlap_ratio
    return [
        (s, w, min(n, lat_mid + dlat), min(e, lon_mid + dlon)),
        (s, max(w, lon_mid - dlon), min(n, lat_mid + dlat), e),
        (max(s, lat_mid - dlat), w, n, min(e, lon_mid + dlon)),
        (max(s, lat_mid - dlat), max(w, lon_mid - dlon), n, e),
    ]


def grid(bbox, max_cell_deg, overlap_ratio=0.02):
    """Regular grid of cells no larger than max_cell_deg on a side."""
    s, w, n, e = bbox
    rows = max(1, math.ceil((n - s) / max_cell_deg))
    cols = max(1, math.ceil((e - w) / max_cell_deg))
    dlat, dlon = (n - s) / rows, (e - w) / cols
    cells = []
    for r in range(rows):
        for c in range(cols):
            cs, cw = s + r * dlat, w + c * dlon
            cn, ce = cs + dlat, cw + dlon
            pad_lat, pad_lon = dlat * overlap_ratio, dlon * overlap_ratio
            cells.append((max(s, cs - pad_lat), max(w, cw - pad_lon), min(n, cn + pad_lat), min(e, ce + pad_lon)))
    return cells


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def contains(bbox, lat, lon):
    s, w, n, e = bbox
    return s <= lat <= n and w <= lon <= e
