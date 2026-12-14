"""
Excel export.

`export_xlsx()` with no arguments behaves exactly like the original:
all leads from get_all() -> exports/qualified_leads.xlsx, single sheet
"Sheet1", every database column, no index, written by pandas + openpyxl.

Optional arguments (used by the FastAPI export endpoint) narrow the scope:
  scope="all"        original behaviour (default)
  scope="qualified"  lead_status in QUALIFIED / READY
  scope="sendable"   database.get_sendable() rules
  scope="sent"       email_sent = 1
  ids=[...]          only the selected rows (row selection in the UI)
"""

from pathlib import Path

import pandas as pd

from config.settings import settings
from database.db import get_all, get_by_ids, get_by_status, get_sendable, get_sent_leads, FIELDS

EXPORT_DIR = Path(settings.export_dir)
P = EXPORT_DIR / "qualified_leads.xlsx"

SCOPES = ("all", "qualified", "sendable", "sent")

COLUMNS = ["id"] + FIELDS


def _rows(scope="all", ids=None):
    if ids:
        return get_by_ids(ids)
    if scope == "all":
        return get_all()
    if scope == "qualified":
        return get_by_status(["QUALIFIED", "READY"])
    if scope == "sendable":
        return get_sendable()
    if scope == "sent":
        return get_sent_leads()
    raise ValueError(f"Unknown export scope: {scope}")


def export_xlsx(scope="all", ids=None, path=None):
    path = Path(path) if path else P
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _rows(scope, ids)
    df = pd.DataFrame(data)
    if df.empty:
        # Keep the header row so the workbook is still meaningful.
        df = pd.DataFrame(columns=COLUMNS)
    df.to_excel(path, index=False, engine="openpyxl")
    return str(path)


def export_count(scope="all", ids=None):
    return len(_rows(scope, ids))
