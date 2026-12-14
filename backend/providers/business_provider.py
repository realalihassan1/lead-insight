"""OpenStreetMap business/place search through the Overpass API.

One bounded-box query per call. Callers split large areas into cells
(see discovery/engine.py). This adapter:

* matches the keyword against name / brand / operator and the main
  business-category tags,
* is globally rate limited and retries with exponential backoff,
* raises OverpassAreaTooLarge when Overpass reports a timeout or memory
  limit, so the caller can split the cell instead of losing it,
* caches responses (OSM_CACHE_TTL_SECONDS) to avoid repeating identical
  queries against public Overpass servers.

For production-scale use point OVERPASS_URLS at a paid or self-hosted
Overpass instance. Nominatim is never used to discover businesses.
"""

import hashlib
import random
import re
import time

import requests

from config.settings import settings
from discovery import cache
from providers.base_provider import BusinessSearchProvider

CATEGORY_KEYS = ("amenity", "shop", "office", "craft", "tourism", "healthcare", "leisure")
_limiter = cache.RateLimiter(settings.osm_min_interval_seconds)
_REGEX_SPECIAL = set(r".^$*+?()[]{}|\\")


class OverpassAreaTooLarge(RuntimeError):
    """Overpass could not finish the query for this cell (timeout / memory)."""


def _escape_term(term):
    escaped = "".join("\\" + ch if ch in _REGEX_SPECIAL else ch for ch in term)
    # Overpass QL string literal: backslashes and quotes must be escaped.
    return escaped.replace("\\", "\\\\").replace('"', '\\"')


def _term_pattern(keyword):
    terms = [part.strip() for part in re.split(r"[,;/]+", str(keyword or "")) if part.strip()]
    return "|".join(_escape_term(term) for term in terms) or "."


def _category_pattern(keyword):
    # OSM category values use underscores ("fast_food", "car_repair").
    terms = [re.sub(r"\s+", "_", part.strip().lower()) for part in re.split(r"[,;/]+", str(keyword or "")) if part.strip()]
    return "|".join(_escape_term(term) for term in terms) or "."


def build_query(keyword, bbox, timeout_s=25):
    south, west, north, east = bbox
    region = f"({south},{west},{north},{east})"
    names = _term_pattern(keyword)
    categories = _category_pattern(keyword)
    key_regex = "|".join(CATEGORY_KEYS)
    return (
        f"[out:json][timeout:{int(timeout_s)}][maxsize:268435456];"
        f"(nwr[~\"^(name|name:en|brand|operator)$\"~\"{names}\",i]{region};"
        f"nwr[~\"^({key_regex})$\"~\"{categories}\",i]{region};);"
        "out center tags;"
    )


def _element_record(element, keyword, country, state, county, city, zip_code):
    tags = element.get("tags") or {}
    point = element if element.get("lat") is not None else element.get("center") or {}
    name = tags.get("name") or tags.get("name:en") or tags.get("brand") or tags.get("operator") or ""
    street = " ".join(part for part in (tags.get("addr:housenumber"), tags.get("addr:street")) if part)
    found_city = tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:village") or ""
    address_parts = [street, tags.get("addr:suburb"), found_city, tags.get("addr:state"),
                     tags.get("addr:postcode"), tags.get("addr:country")]
    address = tags.get("addr:full") or ", ".join(part for part in address_parts if part)
    website = tags.get("contact:website") or tags.get("website") or ""
    if website and not website.lower().startswith(("http://", "https://")):
        website = "https://" + website
    categories = [f"{key}={tags[key]}" for key in CATEGORY_KEYS if tags.get(key)]
    return {
        "business_name": name,
        "website": website,
        "industry": ", ".join(tags[key].replace("_", " ") for key in CATEGORY_KEYS if tags.get(key)) or keyword,
        "description": tags.get("description", ""),
        "address": address,
        "street": street,
        # Only data OSM actually holds; the searched area is not copied in.
        "city": found_city,
        "county": tags.get("addr:county") or "",
        "state": tags.get("addr:state") or "",
        "country": tags.get("addr:country") or "",
        "zip_code": tags.get("addr:postcode") or "",
        "phone": tags.get("contact:phone") or tags.get("phone") or tags.get("contact:mobile") or "",
        "email": tags.get("contact:email") or tags.get("email") or "",
        "contact_name": "",
        "job_title": "",
        "linkedin_url": "",
        "source": "OpenStreetMap",
        "provider_id": f"osm:{element.get('type')}/{element.get('id')}",
        "latitude": point.get("lat"),
        "longitude": point.get("lon"),
        "source_metadata": {"osm_type": element.get("type"), "osm_id": element.get("id"), "categories": categories},
    }


class OSMOverpassProvider(BusinessSearchProvider):
    """Single bounded-area Overpass query; rate limited, retried and cached."""

    def search(self, keyword, country, state="", county="", city="", zip_code="", limit=None, bbox=None,
               request_timeout=None, max_retries=None):
        if not bbox or len(bbox) != 4:
            raise ValueError("OSM search needs a geographic bounding box.")
        south, west, north, east = (float(value) for value in bbox)
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            raise ValueError("Invalid OSM bounding box.")
        query = build_query(keyword, (south, west, north, east))
        key = "osm:" + hashlib.sha256(query.encode()).hexdigest()
        payload = cache.get(key, settings.osm_cache_ttl_seconds)
        if payload is None:
            payload = self._fetch(query, request_timeout=request_timeout, max_retries=max_retries)
            cache.put(key, payload)
        results = []
        for element in payload.get("elements", []):
            record = _element_record(element, keyword, country, state, county, city, zip_code)
            if record["business_name"] and record["latitude"] is not None:
                results.append(record)
        if limit:
            results = results[: max(1, int(limit))]
        return results

    def _fetch(self, query, request_timeout=None, max_retries=None):
        last_error = None
        endpoints = list(settings.overpass_urls)
        retry_count = settings.osm_max_retries if max_retries is None else max(0, int(max_retries))
        timeout = settings.osm_request_timeout_seconds if request_timeout is None else max(1, request_timeout)
        for attempt in range(retry_count + 1):
            endpoint = endpoints[attempt % len(endpoints)]
            _limiter.wait()
            try:
                response = requests.post(endpoint, data={"data": query},
                                         headers={"User-Agent": settings.user_agent},
                                         timeout=timeout)
                status = getattr(response, "status_code", 200)
                if status in (429, 502, 503, 504):
                    last_error = RuntimeError(f"Overpass HTTP {status}")
                    time.sleep(min(30, (2 ** attempt) + random.random()))
                    continue
                response.raise_for_status()
                payload = response.json()
            except requests.Timeout as exc:
                raise OverpassAreaTooLarge(f"Overpass request timed out: {exc}") from exc
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                time.sleep(min(30, (2 ** attempt) + random.random()))
                continue
            remark = str(payload.get("remark") or "")
            if "timed out" in remark or "out of memory" in remark.lower():
                raise OverpassAreaTooLarge(remark)
            return payload
        raise RuntimeError(f"OpenStreetMap Overpass search failed: {last_error}")
