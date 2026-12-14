"""Integration readiness for the UI. Never returns secrets or file contents.

Status values:
  configured        required settings/data are in place
  public            works through a public endpoint that needs no key
  not_configured    a required setting is empty
  pending_dataset   code is in place but the dataset has not been set up
  disabled          switched off in .env
  error             configured, but the configured resource is missing/unreachable
"""

import json
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

from config.settings import settings

LABELS = {
    "configured": "configured",
    "public": "public endpoint",
    "not_configured": "not set",
    "pending_dataset": "pending dataset setup",
    "disabled": "disabled",
    "error": "error",
}


def _entry(key, name, status, detail):
    return {"key": key, "name": name, "status": status, "label": LABELS[status], "ok": status in ("configured", "public"),
            "detail": detail}


def osm_status():
    if not settings.osm_enabled:
        return _entry("osm", "OpenStreetMap", "disabled", "OSM_ENABLED=false.")
    hosts = ", ".join(urlsplit(u).netloc for u in settings.overpass_urls)
    if settings.overpass_urls_custom:
        return _entry("osm", "OpenStreetMap", "configured", f"Overpass: {hosts}.")
    return _entry("osm", "OpenStreetMap", "public",
                  f"Public Overpass ({hosts}); no API key exists or is needed. Set OVERPASS_URLS for production volume.")


def overture_status():
    from providers.overture_provider import local_dataset_files
    path = str(settings.overture_places_path or "").strip()
    if path:
        files = local_dataset_files()
        if files:
            manifest = Path(files[0]).with_suffix(".json")
            release = ""
            if manifest.is_file():
                try:
                    release = json.loads(manifest.read_text()).get("release", "")
                except ValueError:
                    release = ""
            return _entry("overture", "Overture Maps", "configured",
                          f"{len(files)} local dataset file(s)" + (f", release {release}" if release else "") + ".")
        if settings.overture_remote_enabled:
            return _entry("overture", "Overture Maps", "configured",
                          "Local dataset missing; using the public S3 release (slower).")
        return _entry("overture", "Overture Maps", "error", "OVERTURE_PLACES_PATH is set but no Parquet files were found there.")
    if settings.overture_remote_enabled:
        return _entry("overture", "Overture Maps", "configured",
                      "Public S3 release" + (f" {settings.overture_release}" if settings.overture_release else " (latest)")
                      + "; slower than a local extract.")
    return _entry("overture", "Overture Maps", "pending_dataset",
                  "Set OVERTURE_PLACES_PATH to a regional extract, or OVERTURE_REMOTE_ENABLED=true.")


def integrations():
    """Ordered as required: ONEXA Personalized Intelligence first."""
    smtp_ok = bool(settings.smtp_host and settings.smtp_username and settings.smtp_password)
    return [
        _entry("gemini", "ONEXA Personalized Intelligence", "configured" if settings.gemini_api_key else "not_configured",
               "AI writing and analysis."),
        _entry("foursquare", "Foursquare", "configured" if settings.foursquare_api_key else "not_configured",
               "Places Search API."),
        _entry("smtp", "SMTP", "configured" if smtp_ok else "not_configured", "Email sending."),
        osm_status(),
        overture_status(),
    ]


def check(key):
    """Live connectivity check for one data-source integration."""
    started = time.monotonic()
    if key == "osm":
        base = osm_status()
        if base["status"] == "disabled":
            return {**base, "live": False}
        url = settings.overpass_urls[0].rsplit("/", 1)[0] + "/status"
        try:
            r = requests.get(url, timeout=10, headers={"User-Agent": settings.user_agent})
            ok = r.status_code == 200
            detail = "Overpass reachable." if ok else f"Overpass answered HTTP {r.status_code}."
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"Overpass unreachable: {type(exc).__name__}."
    elif key == "overture":
        base = overture_status()
        if base["status"] in ("pending_dataset", "error"):
            return {**base, "live": False}
        try:
            from providers.overture_provider import OverturePlacesProvider
            OverturePlacesProvider().search("__connectivity_check__", "", bbox=(0.0, 0.0, 0.001, 0.001))
            ok, detail = True, "Dataset readable."
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, str(exc)[:300]
    else:
        raise KeyError(key)
    entry = base if ok else _entry(key, base["name"], "error", detail)
    return {**entry, "live": ok, "check_detail": detail, "seconds": round(time.monotonic() - started, 2)}
