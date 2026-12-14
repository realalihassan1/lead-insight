"""Start the API using API_HOST / API_PORT from .env.

    python run_api.py            (from the backend/ folder)
"""
import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
VENV_PYTHON = BACKEND_DIR / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")

# Prefer the project-local environment when this launcher was started with a
# global Python, so `python run_api.py` uses the same installed requirements.
if VENV_PYTHON.is_file() and Path(sys.prefix).resolve() != VENV_PYTHON.parent.parent.resolve():
    script = str(Path(sys.argv[0]).resolve())
    raise SystemExit(subprocess.call([str(VENV_PYTHON), script, *sys.argv[1:]], cwd=str(BACKEND_DIR)))

sys.path.insert(0, str(BACKEND_DIR))

import uvicorn  # noqa: E402

from config.settings import settings  # noqa: E402

if __name__ == "__main__":
    reload = "--reload" in sys.argv
    uvicorn.run(
        "api.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=reload,
        app_dir=str(BACKEND_DIR),
    )
