from __future__ import annotations

import json
import logging
import threading
from typing import Literal

from pydantic import BaseModel, Field

from app.config import SETTINGS_PATH

logger = logging.getLogger("mapi.settings")


class AppSettings(BaseModel):
    # Extra field/header names (case-insensitive substrings) redacted at capture time and again on export.
    extra_redact_keys: list[str] = Field(default_factory=list, max_length=200)
    # When true, exports omit request/response bodies entirely.
    export_omit_bodies: bool = False
    slow_threshold_ms: int = Field(default=1000, ge=1, le=600_000)
    normalization: Literal["exact", "smart"] = "smart"
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    auto_validate: bool = True
    sensitive_capture_acknowledged: bool = False


_lock = threading.Lock()


def load_settings() -> AppSettings:
    with _lock:
        if not SETTINGS_PATH.exists():
            return AppSettings()
        try:
            return AppSettings.model_validate_json(SETTINGS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.exception("Settings file is invalid; defaults are in use until it is saved again")
            return AppSettings()


def save_settings(settings: AppSettings) -> AppSettings:
    with _lock:
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = SETTINGS_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(settings.model_dump(), indent=2), encoding="utf-8")
        temporary.replace(SETTINGS_PATH)
    return settings
