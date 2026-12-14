"""
Build a local Overture Maps Places extract for business discovery.

Downloads ONLY the places inside a region (row groups are selected by their
bbox statistics, so the global dataset is never downloaded) and writes one
Parquet file plus a small JSON manifest (release, region, row count).

Examples (run from backend/):

    python scripts/overture_extract.py --country PK
    python scripts/overture_extract.py --country US --name us-texas --bbox 25.8,-106.7,36.5,-93.5
    python scripts/overture_extract.py --place "Lahore, Pakistan"
    python scripts/overture_extract.py --country AE --release 2026-10-21.0

Then set in .env:   OVERTURE_PLACES_PATH=data/overture
(a directory: every extract inside it is used) and restart the backend.

Re-run monthly-ish to move to a newer release; the old file for the same
--name is replaced only after the new one has been written successfully.
Requires internet access to the public bucket s3://overturemaps-us-west-2
(no account or API key). DuckDB's httpfs extension is installed on first use.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

# south, west, north, east
COUNTRY_BBOXES = {
    "PK": (23.6, 60.8, 37.1, 77.9),
    "AE": (22.6, 51.5, 26.1, 56.4),
    "CA": (41.6, -141.1, 83.2, -52.6),
    "US": (18.9, -179.2, 71.4, -66.9),
}

KEEP = ("id", "names", "brand", "taxonomy", "basic_category", "categories", "addresses",
        "websites", "phones", "emails", "confidence", "bbox")


def _place_bbox(text):
    import requests
    from config.settings import settings
    r = requests.get(settings.geocoder_url, params={"q": text, "format": "jsonv2", "limit": 1},
                     headers={"User-Agent": settings.user_agent}, timeout=30)
    r.raise_for_status()
    rows = r.json()
    if not rows:
        raise SystemExit(f"Could not find '{text}'.")
    s, n, w, e = (float(v) for v in rows[0]["boundingbox"])
    return (s, w, n, e)


def extract(bbox, out_dir, name, release=None, source=None, country=None):
    import duckdb
    from providers.overture_provider import S3_TEMPLATE, latest_release

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    remote = source is None
    if remote:
        release = release or latest_release()
        source = S3_TEMPLATE.format(release=release)
    s, w, n, e = bbox
    final = out_dir / f"{name}.parquet"
    tmp = out_dir / f".{name}.parquet.part"
    started = time.time()
    con = duckdb.connect()
    if remote:
        con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
    cols = {r[0] for r in con.execute("DESCRIBE SELECT * FROM read_parquet(?, hive_partitioning=1) LIMIT 0", [source]).fetchall()}
    select = ", ".join(c for c in KEEP if c in cols)
    where = "bbox.xmin <= ? AND bbox.xmax >= ? AND bbox.ymin <= ? AND bbox.ymax >= ?"
    params = [source, e, w, n, s]
    if country:
        where += " AND (addresses IS NULL OR len(addresses) = 0 OR addresses[1].country IS NULL OR addresses[1].country = ?)"
        params.append(country)
    tmp_sql = str(tmp).replace("'", "''")
    con.execute(
        f"COPY (SELECT {select} FROM read_parquet(?, hive_partitioning=1) WHERE {where} "
        f"ORDER BY bbox.ymin, bbox.xmin) TO '{tmp_sql}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 50000)",
        params,
    )
    rows = con.execute("SELECT count(*) FROM read_parquet(?)", [str(tmp)]).fetchone()[0]
    con.close()
    os.replace(tmp, final)
    manifest = {"release": release or "", "bbox": [s, w, n, e], "country": country or "", "rows": rows,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "seconds": round(time.time() - started, 1)}
    final.with_suffix(".json").write_text(json.dumps(manifest, indent=2))
    return final, manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--country", choices=sorted(COUNTRY_BBOXES), help="Extract a whole supported country.")
    ap.add_argument("--bbox", help="south,west,north,east (WGS84). Overrides the country box.")
    ap.add_argument("--place", help='Free-text place, e.g. "Lahore, Pakistan" (one geocoder lookup).')
    ap.add_argument("--name", help="Output file name (default from country/place).")
    ap.add_argument("--release", help="Overture release, e.g. 2026-10-21.0 (default: latest).")
    ap.add_argument("--out-dir", default=str(BACKEND / "data" / "overture"))
    ap.add_argument("--source", help=argparse.SUPPRESS)  # local release copy, used by tests
    args = ap.parse_args(argv)

    if args.bbox:
        bbox = tuple(float(v) for v in args.bbox.split(","))
    elif args.place:
        bbox = _place_bbox(args.place)
    elif args.country:
        bbox = COUNTRY_BBOXES[args.country]
    else:
        ap.error("give --country, --bbox or --place")
    name = args.name or (args.country or "".join(ch if ch.isalnum() else "-" for ch in (args.place or "area"))).lower()
    print(f"Extracting Overture places for {name} {bbox} ...", flush=True)
    path, manifest = extract(bbox, args.out_dir, name, args.release, args.source,
                             country=args.country if not (args.bbox or args.place) else None)
    print(f"Wrote {manifest['rows']} places to {path} (release {manifest['release'] or 'local source'}, "
          f"{manifest['seconds']} s).")
    print(f"Set OVERTURE_PLACES_PATH={Path(args.out_dir)} in .env and restart the backend.")


if __name__ == "__main__":
    main()
