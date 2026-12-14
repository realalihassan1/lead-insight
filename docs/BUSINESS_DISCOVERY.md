# Business Discovery (Foursquare + OpenStreetMap + Overture Maps)

**Find Businesses** on the *Google leads* page searches all three sources at
once and lists every matching business:

```
SEARCH → RESOLVE AREA → SPLIT INTO SUB-AREAS → COLLECT FROM ALL SOURCES (in parallel)
       → NORMALIZE → MERGE DUPLICATES → KEEP INSIDE THE AREA → SAVE → DISPLAY ALL
```

Discovery never qualifies, scores, verifies or rejects anything. A business
with no website, email or phone is still listed. A business found before,
contacted before, in the CRM or in a campaign is still listed, with
informational badges only ("Previously found", "Previously contacted",
"In campaign", "Discarded in CRM").

Email outreach is separate. After a search, **Set Up Campaign →** runs the
existing email-collection step for those businesses and opens campaign setup.
The existing campaign rules apply only to who can be *emailed*, never to what
is *shown*.

## How each source works

| Source | Access | Geography | Notes |
|---|---|---|---|
| Foursquare | `places-api.foursquare.com/places/search`, existing `FOURSQUARE_API_KEY` | Documented `ne`/`sw` rectangles; documented `cursor` pagination from the `Link` header (the API has no `offset`) | Adaptive quadtree: a sub-area that returns a full page is split into 4 and searched again, in parallel (`FOURSQUARE_CONCURRENCY`), within a request budget. Without a resolved boundary it falls back to the existing text `near` search. |
| OpenStreetMap | Overpass API (`OVERPASS_URLS`, empty = public instances) | Bounding-box tiles; a tile Overpass cannot finish is split and retried | Matches name/brand/operator and amenity/shop/office/craft/tourism/healthcare/leisure tags. Rate-limited (1 req/s), retried with backoff, and cached 24 h. Nominatim is **not** used for discovery. |
| Overture Maps | Official Places dataset with DuckDB: a local regional extract, or the public S3 release | `bbox` column filter (only matching row groups are read) | Matches name, brand and category (`taxonomy` / `basic_category` / older `categories`; the query adapts to the release). Cached 7 days. Overture is a monthly dataset, not a live API: new or closed businesses appear only after a new release. |

Area boundaries come from one geocoder lookup per area, cached for 30 days.
It uses public Nominatim by default and requests the boundary polygon.

- **Polygon available** (states, provinces, counties, cities, districts): search cells outside it are skipped, and results outside it are left out (point-in-polygon).
- **Postal / ZIP codes:** there is usually no public boundary, so the search covers `ZIP_FALLBACK_RADIUS_KM` (default 4 km) around the postcode centre. The UI labels this as an *approximate area*.
- **Ambiguous names:** the match must be in the selected country. Administrative areas are preferred, and the UI notes when several places matched.
- **Unknown location:** Foursquare uses its text search; OpenStreetMap and Overture report that no boundary was found.
- `SEARCH_AREA_BBOXES` (existing) still overrides an area with a fixed box.

**Duplicates** are merged only when the evidence says it is the same physical
place:

- the same provider id, or
- matching names within about 60 m, or
- matching names with the same street number or phone within 250 m.

Website, email or brand alone never merges two places. Two different ids from
the same provider are never merged, so separate branches stay separate.
Merged records keep every provider id, the list of sources, and which source
supplied each field.

**Database:** a business found again is matched by provider id (table
`lead_provider_ids`) and updated in place, filling only empty fields. Status,
contact history and campaign fields are never changed, and no duplicate rows
are created. New columns are added automatically on start; no data is removed.

**Speed:** sources run in parallel. Results so far are published every ~2
seconds while slower sources are still searching, and the table updates
live. Each source has its own time limit, and a slow or failing source never
blocks the others.

## Configuration guide

### 1–5. New variables

All of them are listed in `/.env.example`. All are **optional**: empty means
the safe default shown there, and **none is a credential**.

| Group | Variables | Mandatory? |
|---|---|---|
| All sources | `DISCOVERY_DEFAULT_SOURCES`, `GEOCODER_URL`, `GEOCODER_ENABLED`, `ZIP_FALLBACK_RADIUS_KM` | No |
| Foursquare tuning (key unchanged) | `FOURSQUARE_MAX_REQUESTS`, `FOURSQUARE_CONCURRENCY`, `FOURSQUARE_MIN_CELL_KM`, `FOURSQUARE_PAGES_PER_CELL`, `FOURSQUARE_TIMEOUT_SECONDS` | No |
| **OpenStreetMap** | `OVERPASS_URLS`, `OSM_ENABLED`, `OSM_MAX_CELL_DEG`, `OSM_MAX_REQUESTS`, `OSM_MIN_INTERVAL_SECONDS`, `OSM_REQUEST_TIMEOUT_SECONDS`, `OSM_MAX_RETRIES`, `OSM_TIMEOUT_SECONDS`, `OSM_CACHE_TTL_SECONDS` | No. Works with the public Overpass endpoints when empty |
| **Overture Maps** | `OVERTURE_PLACES_PATH`, `OVERTURE_REMOTE_ENABLED`, `OVERTURE_RELEASE`, `OVERTURE_CACHE_TTL_SECONDS`, `OVERTURE_MAX_ROWS`, `OVERTURE_THREADS`, `OVERTURE_TIMEOUT_SECONDS` | **One of** `OVERTURE_PLACES_PATH` or `OVERTURE_REMOTE_ENABLED=true` is needed to switch Overture on |

Also recommended (an existing variable): set `USER_AGENT` to something that
identifies you with a contact address, for example
`USER_AGENT=ONEXA-Insight/1.0 (contact@yourcompany.com)`. The public
Nominatim and Overpass usage policies ask for this.

### 6. Credentials

None of these sources requires a credential:

- **Overpass and Nominatim:** public services. For heavy production use, run
  your own Overpass/Nominatim, or use a commercial host, and put its URL in
  `OVERPASS_URLS` / `GEOCODER_URL`.
- **Overture:** a public dataset on AWS S3. No account or key is needed.

### 7. Getting the Overture dataset

**Recommended: a local regional extract** (fast searches).

```bash
cd backend
python scripts/overture_extract.py --country PK          # Pakistan
python scripts/overture_extract.py --country AE          # UAE
python scripts/overture_extract.py --country US --name us-texas --bbox 25.8,-106.7,36.5,-93.5
python scripts/overture_extract.py --place "Toronto, Canada"
```

What the script does:

- Reads only the requested region from the latest Overture release.
- Writes `backend/data/overture/<name>.parquet` plus `<name>.json`, which records the release, area and row count.
- Several extracts can sit in the folder; all are used.
- Whole-country US or Canada extracts are large (several GB). Prefer state- or region-sized `--bbox` extracts.

To update, re-run the same command when Overture publishes a new release
(roughly monthly; see docs.overturemaps.org/release). The old file is
replaced only after the new one has been written.

**Alternative: no setup.** Set `OVERTURE_REMOTE_ENABLED=true` to query the
S3 release directly. It is slower: expect tens of seconds per search,
depending on your network.

### 8. Where to add the variables

Open your existing `.env` (project root, next to `docker-compose.yml`). Do
not change any existing line. Paste the block from `/.env.example` at the
end, then fill in only what you want, e.g.

```
OVERTURE_PLACES_PATH=data/overture
USER_AGENT=ONEXA-Insight/1.0 (contact@yourcompany.com)
```

With Docker, `backend/data` is already a volume, so `data/overture` persists.

### 9. Restart

- **Backend:** restart after changing `.env`.
- **Frontend:** no rebuild is needed; it reads the statuses from the API.

### 10. Verifying each integration

1. In the sidebar, the status panel lists, in order:
   - ONEXA Personalized Intelligence
   - Foursquare
   - SMTP
   - OpenStreetMap (*public endpoint* or *configured*)
   - Overture Maps (*pending dataset setup* until configured, then *configured*)
2. Click **test connection** under OpenStreetMap or Overture Maps. This calls `POST /api/integrations/{osm|overture}/check`, which contacts Overpass or reads the dataset.
3. Run a search, e.g. *KFC / Pakistan / Punjab / City: Lahore*. The **Sources** card shows, for each source:
   - status (Completed / Partial / Failed / Not configured)
   - records retrieved, records in the final results, records found only by that source
   - sub-areas searched and time taken
   - any errors

## Limitations

- Coverage is what the three sources hold. No source has every business, and Overture lags by up to one release.
- Postal-code searches use an approximate radius (labelled in the UI).
- Public Overpass/Nominatim are shared, rate-limited services. Use your own instance for high volume.
- Foursquare usage is billed per request. `FOURSQUARE_MAX_REQUESTS` (default 60) caps each search.
