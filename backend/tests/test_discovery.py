"""
Multi-source business discovery tests (no network).

Foursquare and Overpass are faked at the HTTP-function level; Overture runs
real DuckDB SQL against a local Places-style Parquet file. The scenario is
"KFC in Lahore": many branches of one chain spread over the city, which a
single broad Foursquare request cannot return in full.

Run from backend/:  python -m pytest -q tests/test_discovery.py
"""

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

_TMP = tempfile.mkdtemp(prefix="onexa-discovery-")
# Only used when this file runs on its own; inside the full suite the
# environment from test_api.py is already in place.
os.environ.setdefault("DATABASE_PATH", os.path.join(_TMP, "leads.db"))
os.environ.setdefault("GEOCODER_ENABLED", "false")
os.environ.setdefault("FOURSQUARE_API_KEY", "test-key")

from config.settings import settings  # noqa: E402
import database.db as db  # noqa: E402
import pipeline  # noqa: E402
from discovery import engine, geo  # noqa: E402
from discovery.merge import merge_records  # noqa: E402
import providers.business_provider as osm_module  # noqa: E402

REAL_RESOLVE_AREA = geo.resolve_area  # the harness patches geo.resolve_area
LAHORE = (31.40, 74.20, 31.62, 74.45)  # south, west, north, east
KEYWORD = "KFC"


def _branches():
    """48 distinct KFC branches on a grid + one exactly on the city's centre line."""
    out = []
    for i in range(8):
        for j in range(6):
            lat = 31.41 + i * 0.026
            lon = 74.21 + j * 0.04
            out.append({"id": f"b{i}{j}", "lat": round(lat, 6), "lon": round(lon, 6)})
    # Boundary branch: sits on the first quadtree split line.
    out.append({"id": "edge", "lat": (LAHORE[0] + LAHORE[2]) / 2, "lon": (LAHORE[1] + LAHORE[3]) / 2})
    return out


BRANCHES = _branches()
FSQ_PAGE = 20  # page size used in these tests (engine.FSQ_PAGE is patched)


def fsq_fake(calls):
    """Foursquare Places Search: up to `limit` places inside ne/sw, no cursor.

    Like the real API for a broad area, a full page comes back but no more
    can be paged for that rectangle; only smaller rectangles reveal the rest."""

    def search(**kwargs):
        calls.append(kwargs)
        if kwargs.get("sw") and kwargs.get("ne"):
            s, w = (float(x) for x in kwargs["sw"].split(","))
            n, e = (float(x) for x in kwargs["ne"].split(","))
            inside = [b for b in BRANCHES if s <= b["lat"] <= n and w <= b["lon"] <= e]
        else:
            inside = list(BRANCHES)
        page = []
        for b in inside[: int(kwargs.get("limit", FSQ_PAGE))]:
            record = {
                "business_name": "KFC", "fsq_place_id": b["id"], "provider_id": f"foursquare:{b['id']}",
                "latitude": b["lat"], "longitude": b["lon"], "website": "https://kfc.com.pk",
                "phone": "111-532-532", "email": "", "address": f"Branch {b['id']}, Lahore", "city": "Lahore",
                "source": "Foursquare", "industry": "Fast Food Restaurant",
            }
            if b["id"] == "b01":  # a branch with no website, phone or email anywhere
                record.update(website="", phone="")
            page.append(record)
        return (page, None) if kwargs.get("return_cursor") else page

    return search


OSM_EXTRA = [  # OSM-only places (not in Foursquare)
    {"type": "node", "id": 9001, "lat": 31.55, "lon": 74.33, "tags": {"name": "KFC", "amenity": "fast_food"}},
    {"type": "node", "id": 9002, "lat": 31.45, "lon": 74.40, "tags": {"name": "KFC DHA Phase 6", "amenity": "fast_food", "phone": "+92 42 111 532 532"}},
]


def osm_elements():
    # Same places as Foursquare for half of the branches, a few metres away.
    elements = []
    for k, b in enumerate(BRANCHES[::2]):
        elements.append({"type": "node", "id": 1000 + k, "lat": b["lat"] + 0.0001, "lon": b["lon"] + 0.0001,
                         "tags": {"name": "KFC", "amenity": "fast_food",
                                  **({"website": "kfc.com.pk"} if k == 0 else {})}})
    return elements + OSM_EXTRA


class _Resp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def osm_post_fake(calls, fail=False, too_large_deg=None):
    def post(url, data=None, headers=None, timeout=None):
        query = data["data"]
        calls.append(query)
        if fail:
            raise RuntimeError("Overpass unavailable")
        s, w, n, e = (float(x) for x in re.search(r"\(([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+)\)", query).groups())
        if too_large_deg and (n - s) > too_large_deg:
            return _Resp({"elements": [], "remark": "runtime error: Query timed out in \"query\" at line 1 after 25 seconds."})
        return _Resp({"elements": [el for el in osm_elements() if s <= el["lat"] <= n and w <= el["lon"] <= e]})
    return post


def build_overture_file(path):
    import duckdb
    rows = []
    # A quarter of the branches, plus two Overture-only places and an
    # unrelated business that must not match the keyword.
    for k, b in enumerate(BRANCHES[::4]):
        rows.append((f"ov{k}", "KFC", "fast_food_restaurant", "KFC", f"Branch {b['id']}", "Lahore", "PB", "54000", "PK",
                     ["https://kfc.com.pk"], [], ["lahore@kfc.example"] if k == 0 else [], b["lon"] + 0.00008, b["lat"] - 0.00008))
    rows.append(("ov-only-1", "KFC Johar Town", "fast_food_restaurant", "KFC", "Block G", "Lahore", "PB", "", "PK", [], [], [], 74.29, 31.47))
    rows.append(("ov-only-2", "Kentucky Fried Chicken", "fast_food_restaurant", "KFC", "", "Lahore", "PB", "", "PK", [], [], [], 74.36, 31.58))
    rows.append(("ov-other", "Bundu Khan", "restaurant", None, "", "Lahore", "PB", "", "PK", [], [], [], 74.31, 31.52))
    rows.append(("ov-outside", "KFC Karachi", "fast_food_restaurant", "KFC", "", "Karachi", "SD", "", "PK", [], [], [], 67.0, 24.86))
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE places (
            id VARCHAR, names STRUCT("primary" VARCHAR), taxonomy STRUCT("primary" VARCHAR),
            brand STRUCT(names STRUCT("primary" VARCHAR)),
            addresses STRUCT(freeform VARCHAR, locality VARCHAR, region VARCHAR, postcode VARCHAR, country VARCHAR)[],
            websites VARCHAR[], phones VARCHAR[], emails VARCHAR[],
            bbox STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE))
    """)
    for (pid, name, cat, brand, street, city, region, postcode, country, websites, phones, emails, lon, lat) in rows:
        con.execute(
            "INSERT INTO places VALUES (?, {'primary': ?}, {'primary': ?}, "
            "CASE WHEN ? IS NULL THEN NULL ELSE {'names': {'primary': ?}} END, "
            "[{'freeform': ?, 'locality': ?, 'region': ?, 'postcode': ?, 'country': ?}], ?, ?, ?, "
            "{'xmin': ?, 'xmax': ?, 'ymin': ?, 'ymax': ?})",
            [pid, name, cat, brand, brand, street, city, region, postcode, country, websites, phones, emails,
             lon, lon, lat, lat],
        )
    con.execute(f"COPY places TO '{path}' (FORMAT PARQUET)")
    con.close()


OVERTURE_FILE = os.path.join(_TMP, "places.parquet")
build_overture_file(OVERTURE_FILE)


def clear_cache():
    db.init_db()
    with db.con() as c:
        c.execute("CREATE TABLE IF NOT EXISTS discovery_cache (key TEXT PRIMARY KEY, payload TEXT, created_at REAL)")
        c.execute("DELETE FROM discovery_cache")
        c.commit()


class DiscoveryHarness(unittest.TestCase):
    def setUp(self):
        clear_cache()
        self.fsq_calls, self.osm_calls = [], []
        self._saved = {k: getattr(settings, k) for k in ("overture_places_path", "foursquare_max_requests",
                                                          "foursquare_min_cell_km", "osm_max_cell_deg")}
        self._saved["overture_remote_enabled"] = settings.overture_remote_enabled
        self._saved["discovery_default_sources"] = settings.discovery_default_sources
        # The product default: every source, automatically, no selection.
        object.__setattr__(settings, "discovery_default_sources", ["foursquare", "osm", "overture"])
        object.__setattr__(settings, "overture_places_path", OVERTURE_FILE)
        object.__setattr__(settings, "foursquare_max_requests", 200)
        object.__setattr__(settings, "foursquare_min_cell_km", 0.75)
        osm_module._limiter.min_interval = 0
        self.patches = [
            patch.object(engine, "FSQ_PAGE", FSQ_PAGE),
            patch.object(engine, "search_foursquare", fsq_fake(self.fsq_calls)),
            patch.object(osm_module.requests, "post", osm_post_fake(self.osm_calls)),
            patch.object(geo, "resolve_area", lambda *a, **k: geo.Area(LAHORE, "Lahore, Punjab, Pakistan", "test")),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        for k, v in self._saved.items():
            object.__setattr__(settings, k, v)

    def find(self, sources=None, **kw):
        return pipeline.find_businesses(KEYWORD, "Pakistan", "Punjab", "Lahore", "Lahore", "", kw.pop("limit", None),
                                        sources=sources, **kw)

    @staticmethod
    def ids(result):
        return {pid for lead in result["leads"] for pid in lead["provider_ids"]}


class T1IndividualSources(DiscoveryHarness):
    def test_01_foursquare_alone(self):
        r = self.find(["foursquare"])
        self.assertEqual(set(r["provider_summary"]["returned"]), {"Foursquare"})
        self.assertEqual(r["unique_count"], len(BRANCHES))
        self.assertTrue(all(c.get("sw") and c.get("ne") for c in self.fsq_calls), "documented ne/sw only")
        self.assertTrue(all("offset" not in c for c in self.fsq_calls), "no undocumented offset paging")

    def test_02_osm_alone(self):
        r = self.find(["osm"])
        self.assertEqual(r["unique_count"], len(osm_elements()))
        self.assertTrue(all(pid.startswith("osm:") for pid in self.ids(r)))

    def test_03_overture_alone(self):
        r = self.find(["overture"])
        names = {lead["business_name"] for lead in r["leads"]}
        self.assertNotIn("Bundu Khan", names, "keyword must still match")
        self.assertNotIn("KFC Karachi", names, "only the selected area is queried")
        self.assertIn("Kentucky Fried Chicken", names, "brand match")
        self.assertEqual(r["unique_count"], len(BRANCHES[::4]) + 2)


class T2Combined(DiscoveryHarness):
    def test_04_to_07_combined_dedupe_and_branches(self):
        r = self.find(["foursquare", "osm", "overture"])
        s = r["provider_summary"]
        # 49 Foursquare branches + 2 OSM-only + 2 Overture-only places.
        self.assertEqual(r["unique_count"], len(BRANCHES) + len(OSM_EXTRA) + 2)
        self.assertGreater(s["duplicates"], 0)
        # Overlapping branches carry all their sources and provenance.
        b00 = next(l for l in r["leads"] if "foursquare:b00" in l["provider_ids"])
        self.assertEqual(set(b00["sources"]), {"Foursquare", "OpenStreetMap", "Overture Maps"})
        self.assertEqual(b00["email"], "lahore@kfc.example")
        self.assertEqual(b00["field_sources"]["email"], "Overture Maps")
        self.assertEqual(b00["website"], "https://kfc.com.pk")
        # Foursquare has no website for b00; Overture outranks OSM for the fill.
        self.assertEqual(b00["field_sources"]["website"], "Foursquare")
        # Same brand + same website + same hotline, different places: all kept.
        kfc_fsq = [l for l in r["leads"] if any(p.startswith("foursquare:") for p in l["provider_ids"])]
        self.assertEqual(len(kfc_fsq), len(BRANCHES))

    def test_merge_unit_rules(self):
        same_site = [
            {"source": "Foursquare", "provider_id": "foursquare:1", "business_name": "KFC", "website": "https://kfc.com.pk", "latitude": 31.5, "longitude": 74.3},
            {"source": "Foursquare", "provider_id": "foursquare:2", "business_name": "KFC", "website": "https://kfc.com.pk", "latitude": 31.5003, "longitude": 74.3002},
        ]
        merged, dups = merge_records(same_site)
        self.assertEqual((len(merged), dups), (2, 0), "two provider places are never merged")
        cross = [
            {"source": "Foursquare", "provider_id": "foursquare:1", "business_name": "Independent Cafe", "phone": "5551234", "latitude": 40.0, "longitude": -70.0},
            {"source": "OpenStreetMap", "provider_id": "osm:node/1", "business_name": "Independent Cafe", "website": "https://cafe.example", "latitude": 40.0002, "longitude": -70.0001},
        ]
        merged, dups = merge_records(cross)
        self.assertEqual((len(merged), dups), (1, 1))
        self.assertEqual(merged[0]["phone"], "5551234")
        self.assertEqual(merged[0]["field_sources"], {"business_name": "Foursquare", "phone": "Foursquare",
                                                      "latitude": "Foursquare", "longitude": "Foursquare",
                                                      "website": "OpenStreetMap"})
        far = [dict(cross[0]), dict(cross[1], latitude=40.01)]
        self.assertEqual(len(merge_records(far)[0]), 2, "same name 1 km apart = different place")


class T3Geography(DiscoveryHarness):
    def test_08_to_11_partitioning_boundary_and_coverage(self):
        r = self.find(["foursquare"])
        regions = r["provider_summary"]["regions_searched"]["Foursquare"]
        self.assertGreater(regions, 1, "large area is split into smaller regions")
        self.assertGreater(len({(c["sw"], c["ne"]) for c in self.fsq_calls}), 4)
        self.assertIn("foursquare:edge", self.ids(r), "business on a region boundary is found")
        # Coverage vs one broad request.
        broad = engine.search_foursquare(keyword=KEYWORD, limit=FSQ_PAGE)
        self.assertLess(len({p["provider_id"] for p in broad}), r["unique_count"])

    def test_osm_splits_cells_that_overpass_cannot_finish(self):
        with patch.object(osm_module.requests, "post", osm_post_fake(self.osm_calls, too_large_deg=0.1)):
            r = self.find(["osm"])
        self.assertGreater(len(self.osm_calls), 1)
        self.assertEqual(r["unique_count"], len(osm_elements()))
        self.assertEqual(r["provider_summary"]["providers"]["OpenStreetMap"]["status"], "success")

    def test_grid_and_split_cover_the_area(self):
        cells = geo.grid(LAHORE, 0.1)
        for b in BRANCHES:
            self.assertTrue(any(geo.contains(c, b["lat"], b["lon"]) for c in cells))
        for b in BRANCHES:
            self.assertTrue(any(geo.contains(c, b["lat"], b["lon"]) for c in geo.split4(LAHORE)))


class T3bBoundaries(DiscoveryHarness):
    # Western half of Lahore's box as a polygon (plus a hole) - results east of
    # 74.325 must be left out, and search cells there must not be requested.
    POLY = {"type": "Polygon", "coordinates": [
        [[74.20, 31.40], [74.325, 31.40], [74.325, 31.62], [74.20, 31.62], [74.20, 31.40]],
        [[74.24, 31.50], [74.26, 31.50], [74.26, 31.52], [74.24, 31.52], [74.24, 31.50]],
    ]}

    def test_polygon_filtering_and_cell_pruning(self):
        area = geo.Area(LAHORE, "Lahore", "test", polygon=self.POLY)
        with patch.object(geo, "resolve_area", lambda *a, **k: area):
            r = self.find(["foursquare", "osm", "overture"])
        for lead in r["leads"]:
            if lead["search_latitude"] is not None:
                self.assertTrue(geo.point_in_geometry(lead["search_latitude"], lead["search_longitude"], self.POLY))
        self.assertGreater(r["provider_summary"]["outside_boundary"], 0)
        east_cells = [c for c in self.fsq_calls if float(c["sw"].split(",")[1]) > 74.33]
        self.assertEqual(east_cells, [], "cells fully outside the polygon are never requested")

    def _geocode(self, rows, **kwargs):
        clear_cache()
        with patch.object(geo.requests, "get", lambda *a, **k: _Resp(rows)), \
                patch.object(geo._geocoder_limiter, "wait", lambda: None):
            object.__setattr__(settings, "geocoder_enabled", True)
            try:
                return REAL_RESOLVE_AREA(**kwargs)
            finally:
                object.__setattr__(settings, "geocoder_enabled", False)

    def test_zip_code_without_polygon_uses_documented_radius(self):
        area = self._geocode([{"boundingbox": ["31.52", "31.52", "74.35", "74.35"], "lat": "31.52", "lon": "74.35",
                               "class": "place", "type": "postcode", "address": {"country_code": "pk"}}],
                             country="Pakistan", state="Punjab", city="Lahore", zip_code="54000")
        self.assertEqual(area.precision, "approximate")
        self.assertIn("km of its centre", area.note)
        h, w = geo.bbox_size_km(area.bbox)
        self.assertAlmostEqual(h, 2 * settings.zip_fallback_radius_km, delta=0.1)

    def test_ambiguous_name_prefers_country_and_reports_it(self):
        rows = [
            {"boundingbox": ["38.5", "38.6", "-87.6", "-87.5"], "lat": "38.5", "lon": "-87.5", "class": "boundary",
             "display_name": "Lahore, Indiana, United States", "importance": 0.9, "address": {"country_code": "us"}},
            {"boundingbox": ["31.40", "31.62", "74.20", "74.45"], "lat": "31.5", "lon": "74.3", "class": "boundary",
             "display_name": "Lahore, Punjab, Pakistan", "importance": 0.7, "address": {"country_code": "pk"},
             "geojson": self.POLY},
            {"boundingbox": ["31.0", "31.9", "74.0", "74.6"], "lat": "31.5", "lon": "74.3", "class": "boundary",
             "display_name": "Lahore District, Punjab, Pakistan", "importance": 0.5, "address": {"country_code": "pk"}},
        ]
        area = self._geocode(rows, country="Pakistan", state="Punjab", city="Lahore")
        self.assertEqual(area.bbox, LAHORE)
        self.assertEqual(area.precision, "polygon")
        self.assertIn("Several places match", area.note)

    def test_unknown_location_degrades_gracefully(self):
        area = self._geocode([], country="Pakistan", state="Punjab", city="Atlantis")
        self.assertIsNone(area.bbox)
        with patch.object(geo, "resolve_area", lambda *a, **k: area):
            r = self.find(["foursquare", "osm", "overture"])
        s = r["provider_summary"]
        self.assertEqual(s["providers"]["Foursquare"]["status"], "success", "text location search still runs")
        self.assertEqual(s["providers"]["OpenStreetMap"]["status"], "failed")
        self.assertIn("boundary", s["provider_errors"]["OpenStreetMap"])


class T4NoQualification(DiscoveryHarness):
    def test_12_to_15_missing_contacts_appear_and_nothing_qualifies(self):
        boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError("qualification ran during discovery"))  # noqa: E731
        with patch.object(pipeline, "score", boom), patch.object(pipeline, "qualify", boom), \
                patch.object(pipeline, "GeminiClient", boom), patch.object(pipeline.WebsiteScraper, "enrich", boom):
            r = self.find(["foursquare", "osm"])
        self.assertTrue(any("foursquare:b00" in l["provider_ids"] for l in r["leads"]))
        osm_only = next(l for l in r["leads"] if l["provider_ids"] == ["osm:node/9001"])
        self.assertEqual((osm_only["email"], osm_only["website"], osm_only["phone"]), ("", "", ""))
        self.assertTrue(all(l["lead_status"] in ("NEW", "") or l.get("previously_discovered") for l in r["leads"]))
        self.assertTrue(all(not l.get("qualification_reason") for l in r["leads"]))


class T5History(DiscoveryHarness):
    def test_16_to_20_repeat_searches_show_everything(self):
        first = self.find(["foursquare", "overture"])
        second = self.find(["foursquare", "overture"])
        self.assertEqual(first["unique_count"], second["unique_count"])
        self.assertTrue(all(l["previously_discovered"] for l in second["leads"]))
        self.assertEqual({l["id"] for l in first["leads"]}, {l["id"] for l in second["leads"]},
                         "existing rows are reused, not duplicated")

        contacted = second["leads"][0]["id"]
        in_campaign = second["leads"][1]["id"]
        discarded = second["leads"][2]["id"]
        db.update_lead_fields(contacted, {"email_sent": 1, "lead_status": "SENT", "sent_at": "2026-10-01T10:00:00",
                                          "email": "branch@example.com"})
        db.init_email_log()
        db.log_email("cmp-1", contacted, "KFC", "branch@example.com", "Hi", "Body", "SENT", "", False)
        db.update_lead_fields(in_campaign, {"campaign_id": "cmp-2", "lead_status": "QUALIFIED"})
        db.update_lead_fields(discarded, {"lead_status": "DISCARDED"})

        third = self.find(["foursquare", "overture"])
        by_id = {l["id"]: l for l in third["leads"]}
        self.assertEqual(len(third["leads"]), second["unique_count"])
        self.assertTrue(by_id[contacted]["previously_contacted"])
        self.assertTrue(by_id[contacted]["last_contacted_at"])
        self.assertEqual(by_id[contacted]["lead_status"], "SENT", "history is not overwritten")
        self.assertEqual(by_id[contacted]["email"], "branch@example.com")
        self.assertIn("cmp-2", by_id[in_campaign]["campaigns"])
        self.assertEqual(by_id[discarded]["lead_status"], "DISCARDED")
        self.assertIn(discarded, by_id)

        # Find & Qualify returns every discovered business, including sent / discarded ones.
        with patch.object(pipeline.WebsiteScraper, "enrich", lambda self, url: {}):
            fq = pipeline.find_and_qualify(KEYWORD, "Pakistan", "Punjab", "Lahore", "Lahore", "", None,
                                           sources=["foursquare", "overture"])
        fq_ids = {l["id"] for l in fq["leads"]}
        self.assertTrue({contacted, in_campaign, discarded} <= fq_ids)
        self.assertEqual(len(fq["leads"]), third["unique_count"])


class T6Reliability(DiscoveryHarness):
    def test_21_22_one_provider_failing(self):
        with patch.object(osm_module.requests, "post", osm_post_fake(self.osm_calls, fail=True)), \
                patch.object(osm_module.time, "sleep", lambda *_: None):
            r = self.find(["foursquare", "osm", "overture"])
        s = r["provider_summary"]
        self.assertTrue(s["partial"])
        self.assertEqual(s["providers"]["OpenStreetMap"]["status"], "failed")
        self.assertIn("OpenStreetMap", s["provider_errors"])
        self.assertEqual(s["providers"]["Foursquare"]["status"], "success")
        self.assertEqual(s["providers"]["Overture Maps"]["status"], "success")
        self.assertEqual(r["unique_count"], len(BRANCHES) + 2)

    def test_all_providers_failing_is_an_error(self):
        def broken(**kwargs):
            raise RuntimeError("Foursquare API failed (HTTP 401): bad key")
        with patch.object(engine, "search_foursquare", broken):
            with self.assertRaisesRegex(RuntimeError, "All business sources failed"):
                self.find(["foursquare"])

    def test_provider_timeout_keeps_other_results(self):
        import time as _time
        slow = osm_post_fake(self.osm_calls)

        def very_slow(*a, **k):
            _time.sleep(3)
            return slow(*a, **k)

        object.__setattr__(settings, "osm_timeout_seconds", 1)
        try:
            with patch.object(osm_module.requests, "post", very_slow), patch.object(engine, "RUNNERS", {
                **engine.RUNNERS, "OpenStreetMap": (engine.run_osm, lambda: 1)}):
                started = _time.monotonic()
                r = self.find(["foursquare", "osm"])
        finally:
            object.__setattr__(settings, "osm_timeout_seconds", 180)
        self.assertLess(_time.monotonic() - started, 40)
        self.assertEqual(r["provider_summary"]["providers"]["Foursquare"]["status"], "success")
        self.assertGreaterEqual(r["unique_count"], len(BRANCHES))

    def test_not_configured_sources_are_reported_not_failed(self):
        object.__setattr__(settings, "overture_places_path", "")
        object.__setattr__(settings, "overture_remote_enabled", False)
        key = settings.foursquare_api_key
        object.__setattr__(settings, "foursquare_api_key", "")
        try:
            with patch.dict(os.environ, {"FOURSQUARE_API_KEY": ""}):
                r = self.find()  # all three, automatically
        finally:
            object.__setattr__(settings, "foursquare_api_key", key)
        s = r["provider_summary"]
        self.assertEqual(s["providers"]["Overture Maps"]["status"], "not_configured")
        self.assertEqual(s["providers"]["Foursquare"]["status"], "not_configured")
        self.assertEqual(s["not_configured"], ["Foursquare", "Overture Maps"])
        self.assertEqual(r["unique_count"], len(osm_elements()), "OpenStreetMap still answers")
        self.assertFalse(s["partial"])

    def test_nothing_configured_is_a_clear_error(self):
        object.__setattr__(settings, "overture_places_path", "")
        object.__setattr__(settings, "osm_enabled", False)
        key = settings.foursquare_api_key
        object.__setattr__(settings, "foursquare_api_key", "")
        try:
            with patch.dict(os.environ, {"FOURSQUARE_API_KEY": ""}):
                with self.assertRaisesRegex(pipeline.PipelineError, "No business source is configured"):
                    self.find()
        finally:
            object.__setattr__(settings, "osm_enabled", True)
            object.__setattr__(settings, "foursquare_api_key", key)

    def test_no_results_is_an_empty_success(self):
        with patch.object(osm_module.requests, "post", lambda *a, **k: _Resp({"elements": []})):
            r = pipeline.find_businesses("Zzyzx Nonexistent", "Pakistan", "Punjab", "Lahore", "Lahore", "", None,
                                         sources=["osm", "overture"])
        self.assertEqual(r["unique_count"], 0)
        self.assertEqual(r["leads"], [])

    def test_progressive_partial_results(self):
        snapshots = []
        slow = osm_post_fake(self.osm_calls)

        def slow_post(*a, **k):
            import time as _time
            _time.sleep(2.5)
            return slow(*a, **k)

        with patch.object(osm_module.requests, "post", slow_post):
            final = self.find(partial=snapshots.append)
        self.assertTrue(snapshots, "early results were published")
        self.assertIn("OpenStreetMap", snapshots[0]["pending"])
        self.assertGreater(snapshots[0]["unique_count"], 0)
        self.assertGreaterEqual(final["unique_count"], snapshots[-1]["unique_count"])

    def test_23_optional_maximum(self):
        capped = self.find(["foursquare"], limit=10, quantity_enabled=True)
        self.assertEqual(capped["unique_count"], 10)
        self.assertEqual(capped["provider_summary"]["max_results"], 10)
        uncapped = self.find(["foursquare"], limit=5000, quantity_enabled=True)
        self.assertEqual(uncapped["unique_count"], len(BRANCHES), "never padded")
        disabled = self.find(["foursquare"], limit=10, quantity_enabled=False)
        self.assertEqual(disabled["unique_count"], len(BRANCHES), "no default cap when disabled")

    def test_24_combined_target_is_applied_globally_before_source_search_finishes(self):
        snapshots = []
        result = self.find(["foursquare", "osm", "overture"], limit=10, quantity_enabled=True, partial=snapshots.append)
        self.assertEqual(result["unique_count"], 10)
        self.assertEqual(result["provider_summary"]["max_results"], 10)
        self.assertLess(sum(self.fsq_calls.__len__() for _ in [0]) + len(self.osm_calls), 20)
        self.assertTrue(snapshots)
        self.assertLessEqual(max(len(snapshot["leads"]) for snapshot in snapshots), 10)


class T7Adapters(unittest.TestCase):
    def test_overture_extract_script_and_directory_dataset(self):
        from scripts import overture_extract
        out = os.path.join(_TMP, "extracts")
        path, manifest = overture_extract.extract(LAHORE, out, "lahore", release="test", source=OVERTURE_FILE)
        self.assertTrue(path.is_file())
        self.assertEqual(manifest["rows"], len(BRANCHES[::4]) + 3, "only places inside the region")
        from providers.overture_provider import OverturePlacesProvider
        saved = settings.overture_places_path
        object.__setattr__(settings, "overture_places_path", out)
        try:
            clear_cache()
            found = OverturePlacesProvider().search("kfc", "Pakistan", bbox=LAHORE)
            from discovery import status
            st = status.overture_status()
        finally:
            object.__setattr__(settings, "overture_places_path", saved)
        self.assertEqual(len(found), len(BRANCHES[::4]) + 2)
        self.assertEqual(st["status"], "configured")
        self.assertIn("release test", st["detail"])

    def test_integration_panel_order_and_honest_statuses(self):
        from discovery import status
        saved = (settings.overture_places_path, settings.overture_remote_enabled)
        object.__setattr__(settings, "overture_places_path", "")
        object.__setattr__(settings, "overture_remote_enabled", False)
        try:
            items = status.integrations()
            self.assertEqual([i["name"] for i in items],
                             ["ONEXA Personalized Intelligence", "Foursquare", "SMTP", "OpenStreetMap", "Overture Maps"])
            self.assertEqual(items[4]["status"], "pending_dataset")
            self.assertFalse(items[4]["ok"])
            self.assertEqual(items[3]["status"], "public")
            object.__setattr__(settings, "overture_places_path", "/nonexistent/overture")
            self.assertEqual(status.overture_status()["status"], "error")
        finally:
            object.__setattr__(settings, "overture_places_path", saved[0])
            object.__setattr__(settings, "overture_remote_enabled", saved[1])

    def test_foursquare_uses_ne_sw_and_link_header_cursor(self):
        import providers.foursquare_provider as fp
        seen = []

        class R:
            status_code = 200
            headers = {"Link": '<https://places-api.foursquare.com/places/search?cursor=abc123&limit=50>; rel="next"'}

            def json(self):
                return {"results": [{"fsq_place_id": "x1", "name": "KFC", "latitude": 31.5, "longitude": 74.3, "location": {}}]}

        def get(url, headers=None, params=None, timeout=None):
            seen.append(params)
            return R()

        with patch.object(fp, "requests", type("Req", (), {"get": staticmethod(get), "RequestException": Exception})), \
                patch.dict(os.environ, {"FOURSQUARE_API_KEY": "k"}):
            rows, cursor = fp.search_foursquare("KFC", "Pakistan", "Punjab", "", "Lahore", "", 50,
                                                sw="31.4,74.2", ne="31.6,74.4", return_cursor=True)
        self.assertEqual(cursor, "abc123")
        self.assertEqual((seen[0]["sw"], seen[0]["ne"]), ("31.4,74.2", "31.6,74.4"))
        self.assertNotIn("near", seen[0])
        self.assertNotIn("offset", seen[0])
        self.assertEqual(rows[0]["provider_id"], "foursquare:x1")

    def test_osm_query_escapes_keyword_and_keeps_missing_fields(self):
        q = osm_module.build_query('Joe\'s "Café" (Main)', LAHORE)
        self.assertIn('\\\\(Main\\\\)', q)
        self.assertIn('\\"Café\\"', q)
        calls = []
        osm_module._limiter.min_interval = 0
        with patch.object(osm_module.requests, "post", osm_post_fake(calls)):
            clear_cache()
            found = osm_module.OSMOverpassProvider().search("KFC", "Pakistan", "Punjab", bbox=(31.54, 74.32, 31.56, 74.34))
        self.assertEqual([r["provider_id"] for r in found], ["osm:node/9001"])
        self.assertEqual((found[0]["email"], found[0]["website"], found[0]["phone"]), ("", "", ""))

    def test_geocoder_lookup_is_cached(self):
        calls = []

        def get(url, params=None, headers=None, timeout=None):
            calls.append(params)
            return _Resp([{"boundingbox": ["31.40", "31.62", "74.20", "74.45"], "lat": "31.5", "lon": "74.3",
                           "class": "boundary", "address": {"country_code": "pk"}}])

        clear_cache()
        with patch.object(geo.requests, "get", get), patch.object(geo._geocoder_limiter, "wait", lambda: None):
            object.__setattr__(settings, "geocoder_enabled", True)
            try:
                a = geo.resolve_area("Pakistan", "Punjab", "", "Lahore")
                b = geo.resolve_area("Pakistan", "Punjab", "", "Lahore")
            finally:
                object.__setattr__(settings, "geocoder_enabled", False)
        self.assertEqual(a.bbox, LAHORE)
        self.assertEqual(b.bbox, LAHORE)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["city"], "Lahore")


if __name__ == "__main__":
    unittest.main()
