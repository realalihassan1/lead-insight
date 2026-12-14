"""
Start the real backend with external services faked, for browser E2E tests.

    python tests/e2e_server.py <port> <db_path>

Prints the SMTP sink port; GET /__sink on the API port is NOT added —
captured messages are written to <db_path>.smtp.json after each change.
"""

import json
import os
import sys
import threading
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from tests import fakes  # noqa: E402

fakes.ensure_genai_importable()

port = int(sys.argv[1])
db_path = sys.argv[2]
sink = fakes.SMTPSink()
_, sites = fakes.start_sites()

os.environ.update(
    {
        "DATABASE_PATH": db_path,
        "EXPORT_DIR": str(Path(db_path).parent / "exports"),
        "FOURSQUARE_API_KEY": "e2e-key",
        "GEMINI_API_KEY": "e2e-key",
        "SMTP_HOST": "127.0.0.1",
        "SMTP_PORT": str(sink.port),
        "SMTP_USERNAME": "sender@cubix.test",
        "SMTP_PASSWORD": "pw",
        "SMTP_USE_TLS": "false",
        "SENDER_NAME": os.environ.get("SENDER_NAME", "Mason Caldwell"),
        # Discovery: Foursquare fake only, and no network boundary lookups.
        "DISCOVERY_DEFAULT_SOURCES": "foursquare",
        "GEOCODER_ENABLED": "false",
        "DRY_RUN": "true",
        "CORS_ORIGINS": "http://127.0.0.1:3000,http://localhost:3000,https://onexacrm.fineestimating.com",
    }
)

import uvicorn  # noqa: E402
from api.main import app  # noqa: E402

fakes.patch_foursquare(sites)
fakes.patch_gemini()

# Website-Based Smart Outreach: the fake prospect websites run on 127.0.0.1.
import scraper.website_analyzer as website_analyzer  # noqa: E402

website_analyzer.ALLOW_PRIVATE_HOSTS = True
Path(db_path + ".sites.json").write_text(json.dumps(sites))


def dump():
    last = -1
    while True:
        if len(sink.messages) != last:
            last = len(sink.messages)
            Path(db_path + ".smtp.json").write_text(json.dumps(sink.messages))
        time.sleep(0.2)


threading.Thread(target=dump, daemon=True).start()
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
