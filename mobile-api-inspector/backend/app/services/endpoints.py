"""Endpoint normalization: decides which captured URLs count as "the same endpoint".

"exact" keeps every path distinct. "smart" replaces only path segments that are clearly
identifiers (integers, UUIDs, long hex strings, and long tokens that mix letters and digits),
so /users/42 and /users/43 group together but /users/me and /users/settings do not.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
_INT = re.compile(r"^\d+$")
_HEX = re.compile(r"^[0-9a-f]{16,}$", re.IGNORECASE)
_TOKEN = re.compile(r"^(?=.*\d)(?=.*[A-Za-z])[A-Za-z0-9_\-]{20,}$")


def normalize_segment(segment: str) -> str:
    if _INT.match(segment):
        return "{id}"
    if _UUID.match(segment):
        return "{uuid}"
    if _HEX.match(segment):
        return "{hex}"
    if _TOKEN.match(segment):
        return "{token}"
    return segment


def normalize_path(path: str | None, strategy: str = "smart") -> str:
    raw = urlsplit(path or "/").path or "/"
    if strategy == "exact":
        return raw
    return "/".join(normalize_segment(part) if part else part for part in raw.split("/"))


def endpoint_key(method: str | None, host: str | None, path: str | None, strategy: str = "smart") -> str:
    return f"{(method or '?').upper()} {host or '?'}{normalize_path(path, strategy)}"
