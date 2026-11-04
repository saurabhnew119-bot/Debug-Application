from __future__ import annotations

import gzip
import importlib
import json
import sys
from pathlib import Path

import pytest
from mitmproxy import http
from mitmproxy.test import tflow


@pytest.fixture()
def addon(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("MAPI_CAPTURE_PATH", str(tmp_path / "flows.jsonl"))
    monkeypatch.setenv("MAPI_SESSION_ID", "5")
    monkeypatch.setenv("MAPI_EXTRA_REDACT_KEYS", "loyalty_number")
    sys.modules.pop("app.proxy.addon", None)
    module = importlib.import_module("app.proxy.addon")
    yield module, tmp_path / "flows.jsonl"
    sys.modules.pop("app.proxy.addon", None)


def captured(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8").strip().splitlines()[-1])


def test_gzip_body_query_params_and_extra_redaction(addon) -> None:
    module, path = addon
    flow = tflow.tflow(resp=True)
    flow.request.url = "http://api.test/search?q=shoes&tag=a&tag=b&token=abc12345"
    payload = json.dumps({"results": [1, 2], "loyalty_number": "LN-998877"}).encode()
    # make() applies Content-Encoding, so raw_content on the wire is gzip just like a real server response.
    flow.response = http.Response.make(200, payload, {"Content-Type": "application/json", "Content-Encoding": "gzip"})
    assert gzip.decompress(flow.response.raw_content) == payload
    module.FlowCaptureAddon().response(flow)
    record = captured(path)
    assert record["session_id"] == 5
    assert json.loads(record["response_body"])["results"] == [1, 2]
    assert "LN-998877" not in record["response_body"]
    assert record["query_params"] == [["q", "shoes"], ["tag", "a"], ["tag", "b"], ["token", "[REDACTED]"]]
    assert record["capture_category"] == "http"


def test_empty_body_differs_from_missing_and_binary_is_metadata_only(addon) -> None:
    module, path = addon
    empty = tflow.tflow(resp=True)
    empty.response = http.Response.make(204, b"", {})
    module.FlowCaptureAddon().response(empty)
    record = captured(path)
    assert record["response_body"] == "" and record["response_size_bytes"] == 0

    binary = tflow.tflow(resp=True)
    binary.response = http.Response.make(200, b"\x89PNG\r\n\x1a\n" + bytes(100), {"Content-Type": "image/png"})
    module.FlowCaptureAddon().response(binary)
    record = captured(path)
    assert record["response_body"] is None and record["response_size_bytes"] == 108
    assert "image/png" in record["body_note"]


def test_network_error_is_recorded_honestly(addon) -> None:
    module, path = addon
    failed = tflow.tflow(resp=False, err=True)
    module.FlowCaptureAddon().error(failed)
    record = captured(path)
    assert record["status_code"] is None and record["capture_category"] == "network_error" and record["error"]


def _tls_client(address: str, sni: str):
    client = tflow.tclient_conn()
    client.peername = (address, 51000)
    client.sni = sni
    client.error = "OpenSSL Error: ssl/tls alert certificate unknown"
    return client


def test_rejected_host_is_tunnelled_on_the_next_connection_and_recorded(addon) -> None:
    from types import SimpleNamespace

    from mitmproxy import tls

    module, path = addon
    capture = module.FlowCaptureAddon()
    client = _tls_client("192.168.0.126", "pinned.test")
    context = SimpleNamespace(client=client)

    # First attempt: the app refuses the interception certificate.
    capture.tls_failed_client(tls.TlsData(conn=client, context=context))
    rejected = captured(path)
    assert rejected["capture_category"] == "tls_client_rejected"
    assert "TLS passthrough" in rejected["error"]

    # Second attempt from the same device to the same host: tunnelled, not intercepted, still recorded.
    hello = tls.ClientHelloData(context=context, client_hello=SimpleNamespace(sni="pinned.test"))
    capture.tls_clienthello(hello)
    assert hello.ignore_connection is True
    tunnelled = captured(path)
    assert tunnelled["capture_category"] == "tls_passthrough"
    assert tunnelled["host"] == "pinned.test"
    assert tunnelled["client_address"] == "192.168.0.126"
    assert tunnelled["error"] is None

    # A different host from the same device, or the same host from another device, is still intercepted.
    other_host = tls.ClientHelloData(context=context, client_hello=SimpleNamespace(sni="chrome.test"))
    capture.tls_clienthello(other_host)
    assert other_host.ignore_connection is False
    other_device = tls.ClientHelloData(
        context=SimpleNamespace(client=_tls_client("192.168.0.50", "pinned.test")),
        client_hello=SimpleNamespace(sni="pinned.test"),
    )
    capture.tls_clienthello(other_device)
    assert other_device.ignore_connection is False
