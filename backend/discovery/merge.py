"""Unified business records and duplicate merging.

Two records are merged only when they describe the same *physical place*:

* they share a provider record id, or
* their names match and they are within a few dozen metres, or
* their names match and they share a precise street address / phone within
  a short distance, or (no coordinates at all) the same name + address.

Website, email or brand name alone never merge records, so separate branches
of one chain (two KFCs in Lahore) stay separate. Two different ids from the
*same* provider are never merged either: a provider that lists two places has
told us they are two places.
"""

import re
from difflib import SequenceMatcher

from discovery.geo import haversine_m

# Field priority when sources disagree: first non-empty wins.
SOURCE_PRIORITY = ("Foursquare", "Overture Maps", "OpenStreetMap")
MERGE_FIELDS = (
    "business_name", "address", "street", "city", "county", "state", "country", "zip_code",
    "latitude", "longitude", "industry", "website", "email", "phone", "description",
)
NEAR_M = 60          # same name within this distance => same place
ADDRESS_NEAR_M = 250  # same name + same street address/phone within this distance
_STOP = {"the", "and", "of", "co", "company", "ltd", "llc", "inc", "pvt", "private", "limited", "restaurant", "branch"}


def _tokens(name):
    words = re.findall(r"[a-z0-9]+", str(name or "").casefold())
    return [w for w in words if w not in _STOP] or words


def name_key(name):
    return " ".join(_tokens(name))


def names_match(a, b):
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    sa, sb = set(ta), set(tb)
    smaller = min(len(sa), len(sb))
    if smaller and len(sa & sb) / smaller >= 0.8 and len(sa & sb) >= 1:
        return True
    return SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio() >= 0.88


def _street_key(record):
    raw = record.get("street") or str(record.get("address") or "").split(",")[0]
    return " ".join(re.findall(r"[a-z0-9]+", str(raw).casefold()))


def _phone_key(record):
    digits = re.sub(r"\D+", "", str(record.get("phone") or ""))
    return digits[-9:] if len(digits) >= 7 else ""


def _coords(record):
    try:
        lat, lon = float(record.get("latitude")), float(record.get("longitude"))
    except (TypeError, ValueError):
        return None
    if -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0):
        return lat, lon
    return None


def _provider_of(provider_id):
    return str(provider_id).split(":", 1)[0]


def same_place(a, b):
    if not names_match(a.get("business_name"), b.get("business_name")):
        return False
    ca, cb = _coords(a), _coords(b)
    street_a, street_b = _street_key(a), _street_key(b)
    same_street = bool(street_a) and street_a == street_b and any(ch.isdigit() for ch in street_a)
    phone_a, phone_b = _phone_key(a), _phone_key(b)
    same_phone = bool(phone_a) and phone_a == phone_b
    if ca and cb:
        distance = haversine_m(ca[0], ca[1], cb[0], cb[1])
        if distance <= NEAR_M:
            return True
        return distance <= ADDRESS_NEAR_M and (same_street or same_phone)
    full_a = " ".join(re.findall(r"[a-z0-9]+", str(a.get("address") or "").casefold()))
    full_b = " ".join(re.findall(r"[a-z0-9]+", str(b.get("address") or "").casefold()))
    return bool(full_a) and full_a == full_b and (same_street or len(full_a) > 12)


class _Cluster:
    __slots__ = ("records", "ids", "providers_ids")

    def __init__(self, record):
        self.records = [record]
        self.ids = {record["provider_id"]} if record.get("provider_id") else set()
        self.providers_ids = {}
        for pid in self.ids:
            self.providers_ids.setdefault(_provider_of(pid), set()).add(pid)

    def conflicts(self, other):
        """True if the clusters hold different ids from the same provider."""
        for provider, ids in other.providers_ids.items():
            mine = self.providers_ids.get(provider)
            if mine and not (mine & ids):
                return True
        return False

    def absorb(self, other):
        self.records.extend(other.records)
        self.ids |= other.ids
        for provider, ids in other.providers_ids.items():
            self.providers_ids.setdefault(provider, set()).update(ids)


def _cell(record, size=0.004):
    c = _coords(record)
    return (int(c[0] // size), int(c[1] // size)) if c else None


def merge_records(records):
    """Return (merged_records, duplicates_removed)."""
    clusters = []
    by_id = {}
    by_cell = {}
    no_coords = []

    for record in records:
        if not str(record.get("business_name") or "").strip():
            # A record without a name still is a business the source returned;
            # keep it under a placeholder rather than dropping it.
            record = {**record, "business_name": record.get("business_name") or "(unnamed business)"}
        pid = record.get("provider_id")
        if pid and pid in by_id:
            by_id[pid].absorb(_Cluster(record))
            continue
        candidate = _Cluster(record)
        target = None
        cell = _cell(record)
        neighbours = []
        if cell:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    neighbours.extend(by_cell.get((cell[0] + dx, cell[1] + dy), []))
            if len(no_coords) < 4000:
                neighbours.extend(no_coords)
        else:
            neighbours = no_coords + [c for bucket in by_cell.values() for c in bucket] if len(clusters) < 4000 else no_coords
        for existing in neighbours:
            if existing.conflicts(candidate):
                continue
            if any(same_place(record, other) for other in existing.records):
                target = existing
                break
        if target is None:
            clusters.append(candidate)
            target = candidate
            if cell:
                by_cell.setdefault(cell, []).append(candidate)
            else:
                no_coords.append(candidate)
        else:
            target.absorb(candidate)
        for i in target.ids:
            by_id[i] = target

    merged = [_combine(cluster.records) for cluster in clusters]
    return merged, len(records) - len(merged)


def _priority(record):
    source = record.get("source") or ""
    return SOURCE_PRIORITY.index(source) if source in SOURCE_PRIORITY else len(SOURCE_PRIORITY)


def _combine(records):
    ordered = sorted(records, key=_priority)
    result = dict(ordered[0])
    field_sources = {}
    for field in MERGE_FIELDS:
        for record in ordered:
            value = record.get(field)
            if value not in (None, "", [], {}):
                result[field] = value
                field_sources[field] = record.get("source") or "unknown"
                break
    sources, provider_ids, metadata = [], [], {}
    for record in ordered:
        source = record.get("source") or "unknown"
        if source not in sources:
            sources.append(source)
        pid = record.get("provider_id")
        if pid and pid not in provider_ids:
            provider_ids.append(pid)
        metadata.setdefault(source, []).append(record.get("source_metadata") or {})
    result["source"] = ", ".join(sources)
    result["sources"] = sources
    result["provider_ids"] = provider_ids
    result["provider_id"] = provider_ids[0] if provider_ids else ""
    result["field_sources"] = field_sources
    result["source_metadata_by_source"] = metadata
    result.pop("source_metadata", None)
    return result
