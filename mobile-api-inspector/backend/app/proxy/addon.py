from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from mitmproxy import http, tls

logger = logging.getLogger("mapi.proxy.addon")

# After a device/app refuses the proxy certificate for a host, later connections from that same device to that
# same host are tunnelled without interception so the app keeps working. The tunnel is still recorded (host,
# time, device IP) as a "tls_passthrough" flow. Disable with MAPI_TLS_PASSTHROUGH=0. Memory lasts for one
# proxy run: restart the proxy after installing/trusting the CA so interception is attempted again.
TLS_PASSTHROUGH = os.environ.get("MAPI_TLS_PASSTHROUGH", "1").strip().lower() not in {"0", "false", "no", "off"}
_REJECTED_PAIRS: set[tuple[str | None, str | None]] = set()

CAPTURE_PATH = Path(os.environ["MAPI_CAPTURE_PATH"])
SESSION_ID = int(os.environ["MAPI_SESSION_ID"])
MAX_BODY_BYTES = int(os.environ.get("MAPI_MAX_BODY_BYTES", str(256 * 1024)))
_EXTRA_KEYS = [key.strip() for key in os.environ.get("MAPI_EXTRA_REDACT_KEYS", "").split(",") if key.strip()]
SENSITIVE_NAME = re.compile(
    r"(authorization|proxy-authorization|cookie|set-cookie|token|secret|password|passwd|api[-_]?key|session[-_]?key|"
    r"email|phone|mobile|first[-_]?name|last[-_]?name|full[-_]?name|date[-_]?of[-_]?birth|dob|ssn|"
    r"social[-_]?security|address|user[-_]?id|customer[-_]?id"
    + "".join(f"|{re.escape(key)}" for key in _EXTRA_KEYS)
    + ")",
    re.IGNORECASE,
)
TEXT_CONTENT = re.compile(r"(text/|json|xml|javascript|x-www-form-urlencoded|graphql)", re.IGNORECASE)
BODY_VALUE = re.compile(
    r'(?i)(["\']?(?:access[_-]?token|refresh[_-]?token|password|passwd|secret|api[_-]?key|email|phone|mobile|'
    r'first[_-]?name|last[_-]?name|full[_-]?name|date[_-]?of[_-]?birth|dob|ssn|social[_-]?security|address|'
    r'user[_-]?id|customer[_-]?id)["\']?\s*[:=]\s*["\']?)[^"\'&,\s}]+'
)
QUERY_SECRET = re.compile(
    r"(?i)([?&](?:authorization|proxy-authorization|cookie|set-cookie|access[_-]?token|refresh[_-]?token|token|"
    r"secret|password|passwd|api[_-]?key|session[_-]?key|email|phone|mobile|first[_-]?name|last[_-]?name|"
    r"full[_-]?name|date[_-]?of[_-]?birth|dob|ssn|social[_-]?security|address|user[_-]?id|customer[_-]?id)=)"
    r"[^&\s\"'#]+"
)


def _redact_headers(headers: http.Headers | None, secrets: tuple[str, ...] = ()) -> dict[str, str] | None:
    """Repeated header names are kept as one entry with values joined by ", " (RFC 9110 field combination)."""
    if headers is None:
        return None
    result: dict[str, str] = {}
    for name, value in headers.items():
        result[name] = "[REDACTED]" if SENSITIVE_NAME.search(name) else _redact_text(value, secrets)
    return result


def _redact_url(url: str) -> str:
    parts = urlsplit(url)
    hostname = parts.hostname or ""
    if ":" in hostname:
        hostname = f"[{hostname}]"
    if parts.port is not None:
        hostname = f"{hostname}:{parts.port}"
    query = [
        (key, "[REDACTED]" if SENSITIVE_NAME.search(key) else value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit((parts.scheme, hostname, parts.path, urlencode(query), parts.fragment))


def _query_params(url: str) -> list[list[str]]:
    """Ordered [name, value] pairs, so repeated parameters are preserved."""
    return [
        [key, "[REDACTED]" if SENSITIVE_NAME.search(key) else value]
        for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True)
    ]


def _redact_text(text: str, secrets: tuple[str, ...] = ()) -> str:
    redacted = QUERY_SECRET.sub(r"\1[REDACTED]", BODY_VALUE.sub(r"\1[REDACTED]", text))
    for secret in secrets:
        redacted = redacted.replace(secret, "[REDACTED]")
    return redacted


def _body(
    content: bytes | None,
    content_type: str | None,
    secrets: tuple[str, ...] = (),
) -> tuple[str | None, int | None, bool]:
    body, size, truncated, _ = _body_with_note(content, content_type, secrets)
    return body, size, truncated


def _body_with_note(
    content: bytes | None,
    content_type: str | None,
    secrets: tuple[str, ...] = (),
) -> tuple[str | None, int | None, bool, str | None]:
    """Returns (stored text, size, truncated, note). An empty body is "" so it stays distinct from "not stored"."""
    if content is None:
        return None, None, False, "No body was received."
    size = len(content)
    if size == 0:
        return "", 0, False, None
    if size > MAX_BODY_BYTES:
        return None, size, True, f"Body of {size} bytes exceeds the {MAX_BODY_BYTES}-byte capture limit; not stored."
    if content_type and not TEXT_CONTENT.search(content_type):
        return None, size, False, f"Non-text content ({content_type}, {size} bytes); metadata only."
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return None, size, False, f"Body ({size} bytes) is not valid UTF-8; treated as binary."
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return _redact_text(text, secrets), size, False, None

    def redact(value: object) -> object:
        if isinstance(value, dict):
            return {
                key: "[REDACTED]" if SENSITIVE_NAME.search(str(key)) else redact(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [redact(item) for item in value]
        if isinstance(value, str):
            return _redact_text(value, secrets)
        return value

    return _redact_text(json.dumps(redact(parsed), ensure_ascii=False), secrets), size, False, None


def _decoded_content(message: http.Message) -> tuple[bytes | None, str | None]:
    """Content with Content-Encoding (gzip/br/deflate/zstd) removed, plus a note when decoding failed."""
    if message.raw_content is None:
        return None, None
    try:
        return message.get_content(strict=True), None
    except ValueError as exc:
        return message.raw_content, f"Content-Encoding could not be decoded: {exc}"


def _request_secrets(request: http.Request) -> tuple[str, ...]:
    values: set[str] = set()
    for name, value in request.headers.items():
        if SENSITIVE_NAME.search(name):
            values.add(value)
            if name.lower() in {"authorization", "proxy-authorization"}:
                pieces = value.split(None, 1)
                if len(pieces) == 2:
                    values.add(pieces[1])
            if "cookie" in name.lower():
                values.update(part.split("=", 1)[1].strip() for part in value.split(";") if "=" in part)
    url_parts = urlsplit(request.pretty_url)
    if url_parts.username:
        values.add(url_parts.username)
    if url_parts.password:
        values.add(url_parts.password)
    for key, value in parse_qsl(url_parts.query, keep_blank_values=True):
        if SENSITIVE_NAME.search(key):
            values.add(value)
    try:
        request_payload = json.loads(request.get_text(strict=False))
    except (json.JSONDecodeError, TypeError, ValueError, UnicodeError):
        request_payload = None
    if "application/x-www-form-urlencoded" in request.headers.get("content-type", "").lower():
        values.update(
            value
            for key, value in parse_qsl(request.get_text(strict=False), keep_blank_values=True)
            if SENSITIVE_NAME.search(key)
        )

    def collect(value: object) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if SENSITIVE_NAME.search(str(key)):
                    if isinstance(item, (str, int, float)):
                        values.add(str(item))
                else:
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(request_payload)
    return tuple(sorted((value for value in values if len(value) >= 4), key=len, reverse=True))


def _append(record: dict[str, object]) -> None:
    try:
        CAPTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with CAPTURE_PATH.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        logger.exception("Unable to persist captured record %s", record.get("flow_id"))


def _peer(conn: object) -> str | None:
    peername = getattr(conn, "peername", None)
    return str(peername[0]) if peername else None


def _write_record(flow: http.HTTPFlow) -> None:
    request = flow.request
    response = flow.response
    secrets = _request_secrets(request)
    request_content, request_decode_note = _decoded_content(request)
    request_body, request_size, request_truncated, request_note = _body_with_note(
        request_content, request.headers.get("content-type"), secrets
    )
    if response is not None:
        response_content, response_decode_note = _decoded_content(response)
        response_body, response_size, response_truncated, response_note = _body_with_note(
            response_content, response.headers.get("content-type"), secrets
        )
    else:
        response_body, response_size, response_truncated = None, None, False
        response_decode_note, response_note = None, "No response was received."
    notes = [
        f"Request: {note}" for note in (request_decode_note, request_note) if note and request.raw_content
    ] + [f"Response: {note}" for note in (response_decode_note, response_note) if note]
    started = request.timestamp_start
    ended = response.timestamp_end if response else None
    duration_ms = round((ended - started) * 1000) if started is not None and ended is not None else None
    timestamp = (
        datetime.fromtimestamp(started, tz=timezone.utc).isoformat()
        if started is not None
        else datetime.now(timezone.utc).isoformat()
    )
    safe_url = _redact_url(request.pretty_url)
    safe_url_parts = urlsplit(safe_url)
    safe_path = safe_url_parts.path + (f"?{safe_url_parts.query}" if safe_url_parts.query else "")
    if flow.error and response is None:
        category = "network_error"
    else:
        category = "https_decrypted" if request.scheme == "https" else "http"
    client = flow.client_conn
    tls_info = None
    if request.scheme == "https":
        tls_info = {
            "sni": client.sni,
            "client_tls_version": client.tls_version,
            "client_cipher": client.cipher,
            "server_tls_version": flow.server_conn.tls_version if flow.server_conn else None,
            "alpn": client.alpn.decode("ascii", "replace") if client.alpn else None,
        }
    record = {
        "flow_id": flow.id,
        "session_id": SESSION_ID,
        "timestamp": timestamp,
        "method": request.method,
        "url": safe_url,
        "host": request.host,
        "path": safe_path,
        "scheme": request.scheme,
        "http_version": request.http_version,
        "status_code": response.status_code if response else None,
        "duration_ms": duration_ms,
        "request_headers": _redact_headers(request.headers),
        "response_headers": _redact_headers(response.headers, secrets) if response else None,
        "query_params": _query_params(request.pretty_url),
        "request_body": request_body,
        "response_body": response_body,
        "request_content_type": request.headers.get("content-type"),
        "request_size_bytes": request_size,
        "response_size_bytes": response_size,
        "request_body_truncated": request_truncated,
        "response_body_truncated": response_truncated,
        "body_note": " ".join(notes) or None,
        "content_type": response.headers.get("content-type") if response else None,
        "is_https": request.scheme == "https",
        "capture_category": category,
        "tls_info": tls_info,
        "client_address": _peer(client),
        "error": _redact_text(flow.error.msg, secrets) if flow.error else None,
    }
    _append(record)


def _write_tls_failure(data: tls.TlsData, category: str, explanation: str) -> None:
    conn = data.conn
    client = data.context.client
    host = conn.sni or (conn.address[0] if getattr(conn, "address", None) else None)
    if category == "tls_client_rejected" and TLS_PASSTHROUGH:
        _REJECTED_PAIRS.add((_peer(client), conn.sni))
        explanation += (
            " Later connections from this device to this host are tunnelled without interception so the app keeps "
            "working (recorded as 'TLS passthrough')."
        )
    _append({
        "flow_id": f"tls-{uuid.uuid4()}",
        "session_id": SESSION_ID,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "method": None,
        "url": f"https://{host}/" if host else None,
        "host": host,
        "path": None,
        "scheme": "https",
        "status_code": None,
        "duration_ms": None,
        "is_https": True,
        "capture_category": category,
        "tls_info": {"sni": conn.sni, "tls_version": conn.tls_version, "detail": conn.error},
        "client_address": _peer(client),
        "body_note": explanation,
        "error": f"{explanation} Detail: {conn.error or 'not reported'}",
    })


def _write_passthrough(data: tls.ClientHelloData) -> None:
    client = data.context.client
    sni = data.client_hello.sni
    host = sni or getattr(client, "sni", None)
    explanation = (
        "This device previously refused the proxy certificate for this host, so the connection was tunnelled "
        "without interception to keep the app working. Only connection metadata is available; no request or "
        "response data was captured. Restart the proxy after installing/trusting the CA to retry interception."
    )
    _append({
        "flow_id": f"tls-{uuid.uuid4()}",
        "session_id": SESSION_ID,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "method": None,
        "url": f"https://{host}/" if host else None,
        "host": host,
        "path": None,
        "scheme": "https",
        "status_code": None,
        "duration_ms": None,
        "is_https": True,
        "capture_category": "tls_passthrough",
        "tls_info": {"sni": sni, "tls_version": None, "detail": "Tunnelled without interception (passthrough)."},
        "client_address": _peer(client),
        "body_note": explanation,
        "error": None,
    })


def should_passthrough(client_address: str | None, sni: str | None) -> bool:
    """True when this device already refused the proxy certificate for this host during the current proxy run."""
    return TLS_PASSTHROUGH and (client_address, sni) in _REJECTED_PAIRS


class FlowCaptureAddon:
    def tls_clienthello(self, data: tls.ClientHelloData) -> None:
        if should_passthrough(_peer(data.context.client), data.client_hello.sni):
            data.ignore_connection = True
            _write_passthrough(data)

    def response(self, flow: http.HTTPFlow) -> None:
        _write_record(flow)

    def error(self, flow: http.HTTPFlow) -> None:
        if flow.response is None:
            _write_record(flow)

    def tls_failed_client(self, data: tls.TlsData) -> None:
        _write_tls_failure(
            data,
            "tls_client_rejected",
            "The device/app refused the proxy's TLS certificate. Likely causes: the mitmproxy CA is not installed "
            "or not fully trusted, or the app pins certificates. Only connection metadata is available.",
        )

    def tls_failed_server(self, data: tls.TlsData) -> None:
        _write_tls_failure(
            data,
            "tls_upstream_failed",
            "The proxy could not establish TLS with the upstream server (certificate validation or protocol failure).",
        )


addons = [FlowCaptureAddon()]
