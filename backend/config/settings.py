"""
Application settings loaded from environment variables / .env.

All variable names used by the original Streamlit project are unchanged
(GEMINI_API_KEY, GEMINI_MODEL, FOURSQUARE_API_KEY, SMTP_*, SENDER_NAME,
MAX_EMAILS_PER_RUN, DRY_RUN, USER_AGENT).

New variables added for the FastAPI migration all have defaults that
reproduce the original behaviour exactly (e.g. the signature defaults are
the values that were previously hardcoded in ai/email_generator.py).
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# backend/ directory (this file lives in backend/config/settings.py)
BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent

# Load .env reliably regardless of the current working directory.
# Priority: real environment > project-root .env > backend/.env
for _candidate in (PROJECT_DIR / ".env", BACKEND_DIR / ".env"):
    if _candidate.is_file():
        load_dotenv(_candidate, override=False)


def b(v, d=False):
    return str(v if v is not None else d).lower() in {"1", "true", "yes", "on"}


def _int(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _path(name, default: Path) -> Path:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    p = Path(raw)
    # Relative paths are resolved against backend/, never the CWD.
    return p if p.is_absolute() else (BACKEND_DIR / p).resolve()


def _list(name, default):
    raw = os.getenv(name, "")
    items = [x.strip() for x in raw.split(",") if x.strip()]
    merged = list(default)
    for item in items:
        if item not in merged:
            merged.append(item)
    return merged


@dataclass(frozen=True)
class Settings:
    # --- AI (original) ---
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")

    # --- Business search (original; read by app.py via os.getenv/getattr) ---
    foursquare_api_key: str = os.getenv("FOURSQUARE_API_KEY", "")
    search_area_bboxes: dict = field(default_factory=lambda: {
        key.strip().lower(): value.strip()
        for key, value in (pair.split("=", 1) for pair in os.getenv("SEARCH_AREA_BBOXES", "").split(";") if "=" in pair)
    })
    # Relative paths resolve against backend/ (like DATABASE_PATH).
    overture_places_path: str = (
        str(_path("OVERTURE_PLACES_PATH", Path(""))) if os.getenv("OVERTURE_PLACES_PATH", "").strip() else ""
    )

    # --- Multi-source business discovery (all optional, safe defaults) ---
    # Sources used when a request does not list any.
    discovery_default_sources: list = field(default_factory=lambda: [
        x.strip().lower() for x in (os.getenv("DISCOVERY_DEFAULT_SOURCES", "").strip() or "foursquare,osm,overture").split(",") if x.strip()
    ])
    # Area boundary lookup (one request per area, cached 30 days). Set empty to disable.
    # Empty = public OpenStreetMap Nominatim (used only to look up the boundary
    # of the selected area, one cached request per area - never to find businesses).
    geocoder_url: str = os.getenv("GEOCODER_URL", "").strip() or "https://nominatim.openstreetmap.org/search"
    geocoder_enabled: bool = b(os.getenv("GEOCODER_ENABLED", "") or "true", True)
    zip_fallback_radius_km: float = float(os.getenv("ZIP_FALLBACK_RADIUS_KM", "") or 4)
    # Foursquare: adaptive bbox subdivision budget.
    foursquare_max_requests: int = max(1, _int("FOURSQUARE_MAX_REQUESTS", 60))
    foursquare_concurrency: int = min(8, max(1, _int("FOURSQUARE_CONCURRENCY", 4)))
    foursquare_pages_per_cell: int = max(1, _int("FOURSQUARE_PAGES_PER_CELL", 3))
    foursquare_min_cell_km: float = float(os.getenv("FOURSQUARE_MIN_CELL_KM", "0.75") or 0.75)
    foursquare_timeout_seconds: int = max(10, _int("FOURSQUARE_TIMEOUT_SECONDS", 180))
    # OpenStreetMap / Overpass.
    # Empty = the public Overpass instances below (no API key exists or is needed).
    overpass_urls_custom: bool = bool(os.getenv("OVERPASS_URLS", "").strip())
    overpass_urls: list = field(default_factory=lambda: [
        x.strip() for x in (os.getenv("OVERPASS_URLS", "").strip()
                            or "https://overpass-api.de/api/interpreter,https://overpass.kumi.systems/api/interpreter"
                            ).split(",") if x.strip()
    ])
    osm_enabled: bool = b(os.getenv("OSM_ENABLED", "") or "true", True)
    osm_max_cell_deg: float = float(os.getenv("OSM_MAX_CELL_DEG", "0.5") or 0.5)
    osm_max_requests: int = max(1, _int("OSM_MAX_REQUESTS", 24))
    osm_min_interval_seconds: float = float(os.getenv("OSM_MIN_INTERVAL_SECONDS", "1.0") or 1.0)
    osm_request_timeout_seconds: int = max(10, _int("OSM_REQUEST_TIMEOUT_SECONDS", 60))
    osm_max_retries: int = max(0, _int("OSM_MAX_RETRIES", 2))
    osm_cache_ttl_seconds: int = max(0, _int("OSM_CACHE_TTL_SECONDS", 24 * 3600))
    osm_timeout_seconds: int = max(10, _int("OSM_TIMEOUT_SECONDS", 180))
    # Overture Maps (public dataset; no API key).
    # Overture data location: OVERTURE_PLACES_PATH (local regional extract,
    # recommended, built with scripts/overture_extract.py) and/or
    # OVERTURE_REMOTE_ENABLED=true (query the public S3 release directly).
    overture_remote_enabled: bool = b(os.getenv("OVERTURE_REMOTE_ENABLED", "") or "false", False)
    overture_release: str = os.getenv("OVERTURE_RELEASE", "")
    overture_cache_ttl_seconds: int = max(0, _int("OVERTURE_CACHE_TTL_SECONDS", 7 * 24 * 3600))
    overture_max_rows: int = max(0, _int("OVERTURE_MAX_ROWS", 20000))
    overture_threads: int = max(1, _int("OVERTURE_THREADS", 4))
    overture_timeout_seconds: int = max(10, _int("OVERTURE_TIMEOUT_SECONDS", 240))

    # --- Present in the original .env but NOT used by any original code ---
    email_finder_api_key: str = os.getenv("EMAIL_FINDER_API_KEY", "")
    email_verification_api_key: str = os.getenv("EMAIL_VERIFICATION_API_KEY", "")

    # --- SMTP (original) ---
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = _int("SMTP_PORT", 587)
    smtp_username: str = os.getenv("SMTP_USERNAME", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_use_tls: bool = b(os.getenv("SMTP_USE_TLS", "true"), True)

    # --- Sending (original) ---
    max_emails_per_run: int = min(max(1, _int("MAX_EMAILS_PER_RUN", 100)), 100)
    dry_run: bool = b(os.getenv("DRY_RUN", "true"), True)
    sender_name: str = os.getenv("SENDER_NAME", "ONEXA Team")
    user_agent: str = os.getenv("USER_AGENT", "B2BLeadAutomationWeek1/0.1")

    # --- ONEXA sender identity / signature defaults ---
    sender_title: str = os.getenv("SENDER_TITLE", "")
    sender_company: str = os.getenv("SENDER_COMPANY", "ONEXA")
    sender_website: str = os.getenv("SENDER_WEBSITE", "")
    sender_email: str = os.getenv("SENDER_EMAIL", "")

    # --- Paths (new; defaults = original relative locations, made absolute) ---
    database_path: Path = _path("DATABASE_PATH", BACKEND_DIR / "data" / "leads.db")
    export_dir: Path = _path("EXPORT_DIR", BACKEND_DIR / "exports")

    # --- Authentication ---
    auth_enabled: bool = b(os.getenv("AUTH_ENABLED", "true"), True)
    jwt_secret: str = os.getenv("JWT_SECRET", "")
    jwt_expiry_minutes: int = max(5, _int("JWT_EXPIRY_MINUTES", 720))
    bootstrap_admin_username: str = os.getenv("BOOTSTRAP_ADMIN_USERNAME", "AH.")
    bootstrap_admin_password: str = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")

    # --- API server (new) ---
    api_host: str = os.getenv("API_HOST", "127.0.0.1")
    api_port: int = _int("API_PORT", 8000)
    cors_origins: list = field(default_factory=lambda: _list(
        "CORS_ORIGINS",
        [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "https://onexacrm.fineestimating.com",
        ],
    ))


settings = Settings()
