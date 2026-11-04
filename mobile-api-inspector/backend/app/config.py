from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent
DATA_DIR = Path(os.environ.get("MAPI_DATA_DIR") or PROJECT_ROOT / "data")


def _database_path() -> Path:
    if os.environ.get("MAPI_DATABASE_PATH"):
        return Path(os.environ["MAPI_DATABASE_PATH"])
    current = DATA_DIR / "mobile_application_inspector.db"
    legacy = DATA_DIR / "mobile_api_inspector.db"  # name before the project was renamed
    if not current.exists() and legacy.exists():
        try:
            legacy.rename(current)
        except OSError:
            return legacy  # still open elsewhere; keep using it rather than starting empty
    return current


DATABASE_PATH = _database_path()
LOGS_DIR = DATA_DIR / "logs"
REPORTS_DIR = DATA_DIR / "reports"
SETTINGS_PATH = DATA_DIR / "settings.json"

DATABASE_URL = f"sqlite:///{DATABASE_PATH}"

PROXY_PORT = 8080
DASHBOARD_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
# Host headers accepted by the API. Rejecting others blocks DNS-rebinding attacks from web pages.
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "testserver"}

MAX_REQUEST_BODY_BYTES = 256 * 1024
MAX_RESPONSE_BODY_BYTES = 256 * 1024
# Upper bound for JSON bodies sent to this API (rule imports are the largest expected payload).
MAX_API_PAYLOAD_BYTES = 2 * 1024 * 1024
