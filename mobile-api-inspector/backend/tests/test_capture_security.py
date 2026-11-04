from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

from mitmproxy import http
from app.proxy.manager import validate_listener_address


def test_proxy_does_not_bind_wildcard_or_loopback_addresses() -> None:
    with pytest.raises(ValueError):
        validate_listener_address("0.0.0.0")
    with pytest.raises(ValueError):
        validate_listener_address("127.0.0.1")
    with pytest.raises(ValueError):
        validate_listener_address("::")


def test_sensitive_url_and_body_data_is_redacted(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MAPI_CAPTURE_PATH", str(tmp_path / "flows.jsonl"))
    monkeypatch.setenv("MAPI_SESSION_ID", "1")
    sys.modules.pop("app.proxy.addon", None)
    addon = importlib.import_module("app.proxy.addon")

    url = addon._redact_url(
        "https://user:password@example.test/items?access_token=url-secret&view=full"
    )
    body, size, truncated = addon._body(
        json.dumps(
            {
                "path": "/items?access_token=echoed-secret",
                "password": "body-secret",
                "echo": "header-secret",
            }
        ).encode(),
        "application/json",
        ("header-secret",),
    )
    request = http.Request.make(
        "GET",
        "https://example.test/private",
        headers={"Authorization": "Bearer header-secret", "Cookie": "sid=cookie-secret"},
    )
    secrets = addon._request_secrets(request)

    assert "user" not in url and "password" not in url
    assert "url-secret" not in url
    assert "view=full" in url
    assert body is not None
    assert "echoed-secret" not in body
    assert "body-secret" not in body
    assert "header-secret" not in body
    assert "header-secret" in secrets and "cookie-secret" in secrets
    assert size is not None and not truncated
