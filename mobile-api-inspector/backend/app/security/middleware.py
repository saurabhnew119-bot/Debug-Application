"""Local-only guard for the dashboard API.

* Host header allow-list: blocks DNS-rebinding, where a web page re-points its own domain at 127.0.0.1.
* Loopback clients only: the API is bound to 127.0.0.1, this is defence in depth if it is ever rebound.
* Body size limit: rejects oversized payloads before they are parsed.
"""
from __future__ import annotations

import ipaddress

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import ALLOWED_HOSTS, MAX_API_PAYLOAD_BYTES

# Starlette's TestClient reports this pseudo address for in-process tests.
_TEST_CLIENT = "testclient"


def is_loopback(host: str | None) -> bool:
    if host == _TEST_CLIENT:
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


class LocalOnlyMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        headers = {key.decode("latin-1").lower(): value.decode("latin-1") for key, value in scope.get("headers", [])}
        host = headers.get("host", "").rsplit(":", 1)[0].strip("[]").lower()
        client = scope.get("client")
        problem = None
        if host not in ALLOWED_HOSTS:
            problem = (400, "Unexpected Host header; the API only serves http://127.0.0.1.")
        elif not is_loopback(client[0] if client else None):
            problem = (403, "The dashboard API accepts loopback connections only.")
        elif scope["type"] == "http":
            try:
                length = int(headers.get("content-length", "0"))
            except ValueError:
                length = MAX_API_PAYLOAD_BYTES + 1
            if length > MAX_API_PAYLOAD_BYTES:
                problem = (413, f"Request body exceeds {MAX_API_PAYLOAD_BYTES} bytes.")
        if problem is None:
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008, "reason": problem[1]})
            return
        response = JSONResponse({"detail": problem[1], "code": problem[0]}, status_code=problem[0])
        await response(scope, receive, send)
