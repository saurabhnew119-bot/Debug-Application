from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from app.database import SessionLocal, init_db
from app.models import FlowRecord, SessionRecord
from app.proxy.manager import ProxyManager, private_ipv4_addresses
from app.services.flow_store import FlowStore


def test_mitmdump_lifecycle_can_be_recovered_and_stopped_safely(tmp_path: Path) -> None:
    addresses = private_ipv4_addresses()
    if not addresses:
        pytest.skip("No private IPv4 interface is available for an integration proxy test.")
    host = addresses[0]
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((host, 0))
        port = listener.getsockname()[1]

    first_manager = ProxyManager(tmp_path)
    try:
        started = first_manager.start(host, port, session_id=987654)
        assert started["running"] is True
        assert started["host"] == host
        assert started["port"] == port

        recovered_manager = ProxyManager(tmp_path)
        recovered = recovered_manager.status()
        assert recovered["running"] is True
        assert recovered["pid"] == started["pid"]
        stopped = recovered_manager.stop()
        assert stopped["stopped"] is True
        assert first_manager.status()["running"] is False
    finally:
        first_manager.stop()


def test_port_conflict_fails_without_claiming_another_listener(tmp_path: Path) -> None:
    addresses = private_ipv4_addresses()
    if not addresses:
        pytest.skip("No private IPv4 interface is available for a proxy integration test.")
    host = addresses[0]
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((host, 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        manager = ProxyManager(tmp_path)
        with pytest.raises(RuntimeError, match="Port .* is already in use"):
            manager.start(host, port, session_id=987655)
        assert manager.status()["running"] is False


def test_http_request_is_captured_redacted_and_persisted(tmp_path: Path) -> None:
    addresses = private_ipv4_addresses()
    if not addresses:
        pytest.skip("No private IPv4 interface is available for a proxy integration test.")
    init_db()
    with SessionLocal() as db:
        session = SessionRecord(name=f"proxy-e2e-{tmp_path.name}")
        db.add(session)
        db.commit()
        db.refresh(session)
        session_id = session.id

    class EchoHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            content = json.dumps({"path": self.path}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), EchoHandler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((addresses[0], 0))
        proxy_port = listener.getsockname()[1]
    manager = ProxyManager(tmp_path)
    store = FlowStore(tmp_path)
    try:
        manager.start(addresses[0], proxy_port, session_id)
        response = httpx.get(
            f"http://127.0.0.1:{server.server_port}/echo?access_token=capture-canary",
            proxy=f"http://{addresses[0]}:{proxy_port}",
            trust_env=False,
            timeout=8,
        )
        assert response.status_code == 200
        manager.stop()

        inserted = store.ingest_new()
        rows, total = store.list_flows(session_id)
        assert len(inserted) == 1
        assert total == 1
        assert rows[0]["method"] == "GET"
        assert rows[0]["status_code"] == 200
        assert rows[0]["url"].endswith("access_token=%5BREDACTED%5D")
        assert "capture-canary" not in json.dumps(rows[0])
    finally:
        manager.stop()
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=2)
        with SessionLocal() as db:
            db.query(FlowRecord).filter(FlowRecord.session_id == session_id).delete(synchronize_session=False)
            db.query(SessionRecord).filter(SessionRecord.id == session_id).delete(synchronize_session=False)
            db.commit()
