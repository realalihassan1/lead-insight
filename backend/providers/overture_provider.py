"""Overture Maps Places adapter (DuckDB + GeoParquet).

Reads the official Overture Places dataset for one bounding box at a time.
Only the row groups whose `bbox` statistics overlap the area are read, so a
search never downloads the global dataset.

Two data locations are supported:

* OVERTURE_PLACES_PATH  - a local Parquet file / directory / glob (for
  example a regional extract made with the `overturemaps` CLI). Fastest.
* otherwise the public release on S3 (no API key):
  s3://overturemaps-us-west-2/release/<release>/theme=places/type=place/*
  The release is OVERTURE_RELEASE, or the latest one listed in Overture's
  STAC catalog (cached).

Overture is a periodically published dataset, not a real-time API; results
are cached for OVERTURE_CACHE_TTL_SECONDS.

The schema has changed across releases (`categories` was replaced by
`taxonomy` / `basic_category` in 2026), so the query adapts to the columns
the dataset actually has. No DuckDB spatial extension is needed: filtering
uses the `bbox` struct columns and point coordinates are read from them.
"""

import hashlib
import json
import re
from pathlib import Path

import requests

from config.settings import settings
from discovery import cache
from providers.base_provider import ProviderNotConfigured

S3_TEMPLATE = "s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/*"
STAC_CATALOG = "https://stac.overturemaps.org/catalog.json"


def latest_release():
    if settings.overture_release:
        return settings.overture_release
    cached = cache.get("overture:latest-release", 12 * 3600)
    if cached:
        return cached
    response = requests.get(STAC_CATALOG, timeout=20, headers={"User-Agent": settings.user_agent})
    response.raise_for_status()
    release = str(response.json().get("latest") or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\d+", release):
        raise RuntimeError("Could not determine the latest Overture release; set OVERTURE_RELEASE.")
    cache.put("overture:latest-release", release)
    return release


def local_dataset_files():
    """Parquet files under OVERTURE_PLACES_PATH (file, directory or glob)."""
    local = str(settings.overture_places_path or "").strip()
    if not local:
        return []
    p = Path(local)
    if p.is_file():
        return [p]
    if p.is_dir():
        return sorted(p.rglob("*.parquet"))
    if any(ch in local for ch in "*?["):
        return sorted(Path(p.anchor or ".").glob(str(p.relative_to(p.anchor)) if p.is_absolute() else local))
    return []


def _source_path():
    local = str(settings.overture_places_path or "").strip()
    if local:
        files = local_dataset_files()
        if not files:
            if settings.overture_remote_enabled:
                return S3_TEMPLATE.format(release=latest_release()), True
            raise RuntimeError("Overture dataset not found at OVERTURE_PLACES_PATH. "
                               "Build it with scripts/overture_extract.py (see docs/BUSINESS_DISCOVERY.md).")
        return [str(f) for f in files], False
    if settings.overture_remote_enabled:
        return S3_TEMPLATE.format(release=latest_release()), True
    raise ProviderNotConfigured("Overture dataset not set up: set OVERTURE_PLACES_PATH (regional extract) "
                                "or OVERTURE_REMOTE_ENABLED=true.")


def _first_text(value):
    if isinstance(value, (list, tuple)):
        for item in value:
            if item:
                return str(item)
        return ""
    return str(value or "")


class OverturePlacesProvider:
    def __init__(self, path=None):
        if path is not None:
            self._override = str(path)
        else:
            self._override = None

    def _path(self):
        if self._override is not None:
            if not Path(self._override).exists() and not any(ch in self._override for ch in "*?["):
                raise RuntimeError("Overture Places is unavailable: dataset path does not exist.")
            return self._override, False
        return _source_path()

    def search(self, keyword, country, state="", county="", city="", zip_code="", limit=None, bbox=None):
        if not bbox or len(bbox) != 4:
            raise ValueError("Overture search requires a geographic bounding box.")
        try:
            import duckdb
        except ImportError as exc:
            raise RuntimeError("Overture Places requires the DuckDB dependency (pip install duckdb).") from exc

        south, west, north, east = (float(value) for value in bbox)
        path, remote = self._path()
        terms = [t.strip().lower() for t in re.split(r"[,;/]+", str(keyword or "")) if t.strip()]
        key = "overture:" + hashlib.sha256(json.dumps([path, terms, round(south, 5), round(west, 5),
                                                       round(north, 5), round(east, 5), limit]).encode()).hexdigest()
        cached = cache.get(key, settings.overture_cache_ttl_seconds)
        if cached is not None:
            rows = cached
        else:
            rows = self._query(duckdb, path, remote, terms, (south, west, north, east), limit=limit)
            cache.put(key, rows)
        results = [self._record(row, keyword) for row in rows]
        if limit:
            results = results[: max(1, int(limit))]
        return results

    def _query(self, duckdb, path, remote, terms, bbox, limit=None):
        south, west, north, east = bbox
        source = "read_parquet(?, hive_partitioning=1, union_by_name=true)"
        try:
            with duckdb.connect() as con:
                if remote:
                    con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
                con.execute(f"SET threads TO {max(1, settings.overture_threads)};")
                columns = {row[0] for row in con.execute(f"DESCRIBE SELECT * FROM {source} LIMIT 0", [path]).fetchall()}

                def has(col):
                    return col in columns

                category_exprs = []
                if has("taxonomy"):
                    category_exprs.append("taxonomy.primary")
                if has("basic_category"):
                    category_exprs.append("basic_category")
                if has("categories"):
                    category_exprs.append("categories.primary")
                category = f"coalesce({', '.join(category_exprs)})" if category_exprs else "NULL"
                brand = "brand.names.primary" if has("brand") else "NULL"
                addr = "addresses[1]" if has("addresses") else None
                select = f"""
                    SELECT id,
                           names.primary AS name,
                           {brand} AS brand,
                           {category} AS category,
                           {addr + '.freeform' if addr else 'NULL'} AS street,
                           {addr + '.locality' if addr else 'NULL'} AS city,
                           {addr + '.region' if addr else 'NULL'} AS region,
                           {addr + '.postcode' if addr else 'NULL'} AS postcode,
                           {addr + '.country' if addr else 'NULL'} AS country,
                           {'websites' if has('websites') else 'NULL'} AS websites,
                           {'phones' if has('phones') else 'NULL'} AS phones,
                           {'emails' if has('emails') else 'NULL'} AS emails,
                           (bbox.ymin + bbox.ymax) / 2 AS latitude,
                           (bbox.xmin + bbox.xmax) / 2 AS longitude
                    FROM {source}
                    WHERE bbox.xmin <= ? AND bbox.xmax >= ? AND bbox.ymin <= ? AND bbox.ymax >= ?
                """
                params = [path, east, west, north, south]
                matchers = []
                for term in terms:
                    like = f"%{term}%"
                    cat_like = "%" + re.sub(r"\s+", "_", term) + "%"
                    matchers.append(f"lower(coalesce(names.primary, '')) LIKE ?")
                    params.append(like)
                    if brand != "NULL":
                        matchers.append(f"lower(coalesce({brand}, '')) LIKE ?")
                        params.append(like)
                    if category != "NULL":
                        matchers.append(f"lower(coalesce({category}, '')) LIKE ?")
                        params.append(cat_like)
                if matchers:
                    select += " AND (" + " OR ".join(matchers) + ")"
                row_limit = min(int(settings.overture_max_rows), int(limit)) if settings.overture_max_rows and limit else int(settings.overture_max_rows or limit or 0)
                if row_limit > 0:
                    select += f" LIMIT {row_limit}"
                cursor = con.execute(select, params)
                names = [d[0] for d in cursor.description]
                return [dict(zip(names, row)) for row in cursor.fetchall()]
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Overture Places query failed: {exc}") from exc

    @staticmethod
    def _record(row, keyword):
        street = row.get("street") or ""
        city = row.get("city") or ""
        region = row.get("region") or ""
        postcode = row.get("postcode") or ""
        country = row.get("country") or ""
        address = ", ".join(part for part in (street, city, region, postcode, country) if part)
        category = str(row.get("category") or "").replace("_", " ")
        return {
            "business_name": row.get("name") or row.get("brand") or "",
            "website": _first_text(row.get("websites")),
            "industry": category or keyword,
            "description": "",
            "address": address,
            "street": street,
            "city": city,
            "county": "",
            "state": region,
            "country": country,
            "zip_code": postcode,
            "phone": _first_text(row.get("phones")),
            "email": _first_text(row.get("emails")),
            "contact_name": "",
            "job_title": "",
            "linkedin_url": "",
            "source": "Overture Maps",
            "provider_id": f"overture:{row.get('id')}",
            "latitude": row.get("latitude"),
            "longitude": row.get("longitude"),
            "source_metadata": {"overture_id": row.get("id"), "category": row.get("category"), "brand": row.get("brand")},
        }
