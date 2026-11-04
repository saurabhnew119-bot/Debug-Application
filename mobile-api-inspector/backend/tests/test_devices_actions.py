"""Android/iOS client identification, action windows and End session, through the real mitmdump proxy.

The "devices" are httpx clients sending real iOS/Android User-Agent strings from this PC: synthetic
traffic that exercises the same capture path a phone uses. It is not traffic from a physical device.
"""
from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

from app.database import init_db
from app.main import app
from app.proxy.manager import private_ipv4_addresses
from app.services.clients import classify
from app.state import flow_store, proxy_manager

IOS_APP = "ShopApp/5.1.2 CFNetwork/1494.0.7 Darwin/23.4.0"
IOS_SAFARI = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 "
              "(KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1")
ANDROID_OKHTTP = "okhttp/4.12.0"
ANDROID_DALVIK = "Dalvik/2.1.0 (Linux; U; Android 14; Pixel 8 Build/AP1A.240305.019)"
ANDROID_CHROME = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/124.0.0.0 Mobile Safari/537.36")


@pytest.mark.parametrize("agent,label,platform", [
    (IOS_APP, "ShopApp (iOS app)", "ios"),
    ("My%20Bank/3.0 CFNetwork/1410 Darwin/22.6.0", "My Bank (iOS app)", "ios"),
    (IOS_SAFARI, "Safari (iOS)", "ios"),
    (ANDROID_OKHTTP, "Android app (okhttp)", "android"),
    (ANDROID_DALVIK, "Android app (Dalvik)", "android"),
    (ANDROID_CHROME, "Chrome (Android)", "android"),
    ("ShopApp/5.1 (Android 14; Pixel 8)", "ShopApp (Android)", "android"),
    ("", None, None),
])
def test_user_agent_classification(agent, label, platform) -> None:
    assert classify(agent) == (label, platform)


@pytest.fixture()
def upstream():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._reply()

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self._reply()

        def _reply(self) -> None:
            body = json.dumps({"path": self.path, "ok": True}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_android_and_ios_traffic_actions_and_end_session(upstream: str) -> None:
    addresses = private_ipv4_addresses()
    if not addresses:
        pytest.skip("No private IPv4 interface is available for a proxy integration test.")
    init_db()
    client = TestClient(app)
    with socket.socket() as probe:
        probe.bind((addresses[0], 0))
        port = probe.getsockname()[1]
    session = client.post("/api/v1/sessions", json={"name": "both platforms", "platform": "both"}).json()
    sid = session["id"]
    started = client.post("/api/v1/proxy/start", json={"session_id": sid, "host": addresses[0], "port": port})
    assert started.status_code == 200, started.text
    proxy = f"http://{addresses[0]}:{port}"

    def device(agent: str, path: str, method: str = "GET") -> None:
        response = httpx.request(method, f"{upstream}{path}", proxy=proxy, trust_env=False, timeout=8,
                                 headers={"User-Agent": agent}, json={"qty": 1} if method == "POST" else None)
        assert response.status_code == 200

    try:
        device(IOS_SAFARI, "/before-action")
        time.sleep(0.05)
        action = client.post(f"/api/v1/sessions/{sid}/actions", json={"name": "Checkout"}).json()
        device(IOS_APP, "/cart", "POST")
        device(ANDROID_OKHTTP, "/cart", "POST")
        device(ANDROID_DALVIK, "/orders/77")
        flow_store.ingest_new()  # live ingestion while the action is open
        stopped = client.post(f"/api/v1/actions/{action['id']}/stop").json()
        time.sleep(0.05)
        device(ANDROID_CHROME, "/after-action")
        flow_store.ingest_new()

        assert stopped["active"] is False and stopped["flow_count"] == 3
        in_action = client.get("/api/v1/flows", params={"session_id": sid, "action_id": action["id"]}).json()
        assert sorted(item["path"] for item in in_action["items"]) == ["/cart", "/cart", "/orders/77"]
        assert client.get("/api/v1/flows", params={"session_id": sid}).json()["total"] == 5

        ios_app = client.get("/api/v1/flows", params={"session_id": sid, "app": "ShopApp (iOS app)"}).json()
        assert ios_app["total"] == 1 and ios_app["items"][0]["client_platform"] == "ios"
        facets = client.get("/api/v1/flows/facets", params={"session_id": sid}).json()
        apps = {item["value"] for item in facets["apps"]}
        assert {"ShopApp (iOS app)", "Safari (iOS)", "Android app (okhttp)", "Android app (Dalvik)", "Chrome (Android)"} <= apps
        # All synthetic "devices" run on this PC, so they share one source address with 5 flows.
        assert [item["count"] for item in facets["devices"]] == [5]
        health = client.get(f"/api/v1/sessions/{sid}/capture-health").json()
        assert health["platforms"] == {"ios": 2, "android": 3}

        listed = client.get(f"/api/v1/sessions/{sid}/actions").json()
        assert listed[0]["name"] == "Checkout" and listed[0]["flow_count"] == 3
        report = client.post("/api/v1/reports", json={"session_id": sid, "format": "json", "action_id": action["id"]})
        assert report.status_code == 201
        exported = json.loads(client.get(report.json()["download_url"]).content)
        assert len(exported["flows"]) == 3

        # End session: stops the proxy, deletes the session's data and clears the proxy log + capture spool.
        assert flow_store.capture_path.stat().st_size > 0
        ended = client.post(f"/api/v1/sessions/{sid}/end").json()
        assert ended == {"ended": True, "proxy_stopped": True, "flows_deleted": 5, "log_files_cleared": True, "note": None}
        assert proxy_manager.status()["running"] is False
        assert client.get(f"/api/v1/sessions/{sid}").status_code == 404
        assert client.get("/api/v1/flows", params={"session_id": sid}).json()["total"] == 0
        assert client.post(f"/api/v1/actions/{action['id']}/stop").status_code == 404
        assert flow_store.capture_path.stat().st_size == 0
        assert proxy_manager.read_logs() == ""
        # Exported evidence is deliberately kept.
        assert client.get(report.json()["download_url"]).status_code == 200
    finally:
        proxy_manager.stop()
