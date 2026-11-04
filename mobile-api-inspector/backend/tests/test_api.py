"""API tests on synthetic flows inserted directly into the (temporary) test database.
None of these records came from a device."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.database import SessionLocal, init_db
from app.main import app
from app.models import FlowRecord

init_db()
client = TestClient(app)


def make_session(**extra) -> int:
    response = client.post("/api/v1/sessions", json={"name": f"api-test-{uuid.uuid4().hex[:6]}", "platform": "ios", **extra})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def add_flow(session_id: int, **overrides) -> int:
    values = {
        "flow_id": f"synthetic-{uuid.uuid4()}", "session_id": session_id, "method": "GET",
        "url": "https://api.test/v1/items/1", "host": "api.test", "path": "/v1/items/1", "scheme": "https",
        "status_code": 200, "duration_ms": 100, "request_headers": {"Authorization": "[REDACTED]", "X-Trace": "abc"},
        "response_headers": {"Content-Type": "application/json"}, "query_params": [],
        "response_body": json.dumps({"id": 1, "status": "OK", "secret_note": "classified"}),
        "response_size_bytes": 30, "content_type": "application/json", "is_https": True,
        "capture_category": "https_decrypted", "timestamp": datetime.now(timezone.utc).replace(tzinfo=None),
    }
    values.update(overrides)
    with SessionLocal() as db:
        record = FlowRecord(**values)
        db.add(record)
        db.commit()
        return record.id


def test_session_crud_search_and_delete() -> None:
    session_id = make_session(app_version="5.1.0", device_model="iPhone 15", os_version="iOS 18.1")
    assert client.patch(f"/api/v1/sessions/{session_id}", json={"notes": "checkout scenario"}).status_code == 200
    found = client.get("/api/v1/sessions", params={"q": "checkout"}).json()
    assert any(item["id"] == session_id and item["device_model"] == "iPhone 15" for item in found)
    add_flow(session_id)
    deleted = client.delete(f"/api/v1/sessions/{session_id}").json()
    assert deleted["flows_deleted"] == 1
    assert client.get(f"/api/v1/sessions/{session_id}").status_code == 404


def test_flow_filtering_sorting_and_pagination() -> None:
    session_id = make_session()
    base = datetime.now(timezone.utc).replace(tzinfo=None)
    add_flow(session_id, status_code=200, duration_ms=50, timestamp=base)
    add_flow(session_id, method="POST", status_code=404, duration_ms=900, host="other.test",
             url="https://other.test/login", path="/login", timestamp=base + timedelta(seconds=1))
    add_flow(session_id, status_code=None, error="connection reset", capture_category="network_error",
             timestamp=base + timedelta(seconds=2))
    page = client.get("/api/v1/flows", params={"session_id": session_id, "limit": 2}).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    assert client.get("/api/v1/flows", params={"session_id": session_id, "status_group": "client_error"}).json()["total"] == 1
    assert client.get("/api/v1/flows", params={"session_id": session_id, "status_group": "network_error"}).json()["total"] == 1
    assert client.get("/api/v1/flows", params={"session_id": session_id, "method": "POST"}).json()["total"] == 1
    assert client.get("/api/v1/flows", params={"session_id": session_id, "host": "other.test"}).json()["total"] == 1
    assert client.get("/api/v1/flows", params={"session_id": session_id, "search": "login"}).json()["total"] == 1
    assert client.get("/api/v1/flows", params={"session_id": session_id, "search": "404"}).json()["total"] == 1
    slowest = client.get("/api/v1/flows", params={"session_id": session_id, "sort": "duration", "order": "desc"}).json()
    assert slowest["items"][0]["duration_ms"] == 900
    since = (base + timedelta(milliseconds=1500)).replace(tzinfo=timezone.utc).isoformat()
    assert client.get("/api/v1/flows", params={"session_id": session_id, "since": since}).json()["total"] == 1
    assert client.get("/api/v1/flows", params={"session_id": session_id, "limit": 0}).status_code == 422


def test_rules_validation_findings_and_catalog() -> None:
    session_id = make_session()
    good = add_flow(session_id, url="https://api.test/v1/items/1", path="/v1/items/1")
    bad = add_flow(session_id, url="https://api.test/v1/items/2", path="/v1/items/2",
                   response_body=json.dumps({"id": 2, "status": "BROKEN"}))
    rule_set = f"set-{uuid.uuid4().hex[:6]}"
    created = client.post("/api/v1/rules", json={
        "name": "Item status allowed", "rule_set": rule_set, "url_pattern": "/v1/items/*", "method": "GET",
        "assertion_type": "json_path_in", "json_path": "$.status", "expected": ["OK"], "severity": "high",
    })
    assert created.status_code == 201, created.text
    rule_id = created.json()["id"]
    assert client.post("/api/v1/rules", json={"name": "bad", "assertion_type": "json_path_in"}).status_code == 422

    result = client.post("/api/v1/validations/run", json={"session_id": session_id, "rule_set": rule_set}).json()
    assert result["results"]["PASS"] == 1 and result["results"]["FAIL"] == 1

    findings = client.get("/api/v1/findings", params={"session_id": session_id, "kind": "rule"}).json()["items"]
    assert len(findings) == 1
    finding = findings[0]
    assert finding["flow_id"] == bad and finding["rule_id"] == rule_id and finding["status"] == "FAIL"
    assert finding["expected"] and finding["actual"] == '"BROKEN"'
    assert "1 of 2" in finding["reproducibility"]
    detail = client.get(f"/api/v1/flows/{bad}").json()
    assert detail["validation_status"] == "FAIL" and detail["findings"][0]["finding_id"] == finding["finding_id"]
    assert client.get(f"/api/v1/flows/{good}").json()["validation_status"] == "PASS"

    catalog = client.get(f"/api/v1/sessions/{session_id}/catalog").json()
    assert catalog[0]["endpoint"] == "GET api.test/v1/items/{id}" and catalog[0]["calls"] == 2
    assert catalog[0]["validation_failures"] == 1 and catalog[0]["p95_ms"] is None
    exact = client.get(f"/api/v1/sessions/{session_id}/catalog", params={"strategy": "exact"}).json()
    assert len(exact) == 2
    analytics = client.get(f"/api/v1/sessions/{session_id}/analytics").json()
    assert analytics["totals"]["flows"] == 2

    exported = client.get("/api/v1/rules/export", params={"rule_set": rule_set}).json()
    assert exported["rules"][0]["name"] == "Item status allowed"
    imported = client.post("/api/v1/rules/import", json={"rules": exported["rules"], "rule_set": rule_set + "-copy"})
    assert imported.json()["imported"] == 1
    copy = client.post(f"/api/v1/rules/{rule_id}/duplicate").json()
    assert copy["name"].endswith("(copy)")
    assert client.delete(f"/api/v1/rules/{copy['id']}").json()["deleted"] is True


@pytest.mark.parametrize("fmt", ["xlsx", "csv", "json", "html"])
def test_reports_are_generated_from_stored_data_with_export_redaction(fmt: str) -> None:
    session_id = make_session()
    add_flow(session_id)
    settings = client.get("/api/v1/settings").json()
    client.put("/api/v1/settings", json={**settings, "extra_redact_keys": ["secret_note", "x-trace"]})
    try:
        created = client.post("/api/v1/reports", json={"session_id": session_id, "format": fmt})
        assert created.status_code == 201, created.text
        download = client.get(created.json()["download_url"])
        assert download.status_code == 200 and len(download.content) > 100
        if fmt in {"json", "html", "csv"}:
            text = download.content.decode("utf-8-sig")
            assert "classified" not in text and "abc" not in text.replace("abcdef", "")
            assert "api.test" in text
    finally:
        client.put("/api/v1/settings", json=settings)


def test_report_download_rejects_path_traversal() -> None:
    assert client.get("/api/v1/reports/..%2F..%2Fbackend%2Frequirements.txt").status_code in {400, 404}
    assert client.get("/api/v1/reports/.env").status_code == 400


def test_security_boundaries() -> None:
    assert client.get("/api/v1/health", headers={"Host": "evil.example"}).status_code == 400
    oversized = client.post("/api/v1/sessions", content=b"x", headers={"Content-Length": str(50 * 1024 * 1024),
                                                                          "Content-Type": "application/json"})
    assert oversized.status_code == 413
    remote = TestClient(app, client=("192.168.1.50", 5000))
    assert remote.get("/api/v1/health").status_code == 403
    assert client.post("/api/v1/proxy/start", json={"session_id": 1, "host": "0.0.0.0", "port": 8080}).status_code in {404, 422}


def test_websocket_accepts_local_dashboard_and_rejects_foreign_origin() -> None:
    session_id = make_session()
    with client.websocket_connect(f"/api/v1/ws/live?session_id={session_id}",
                                  headers={"Origin": "http://127.0.0.1:5173"}) as websocket:
        assert websocket is not None
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/v1/ws/live?session_id={session_id}",
                                      headers={"Origin": "http://evil.example"}) as websocket:
            websocket.receive_text()


def test_demo_session_is_labelled_and_sequence_checks_run() -> None:
    demo = client.post("/api/v1/demo-session").json()
    assert demo["is_demo"] is True and demo["name"].startswith("DEMO")
    flows = client.get("/api/v1/flows", params={"session_id": demo["id"]}).json()["items"]
    assert all(item["host"] == "api.example.invalid" for item in flows)
    result = client.post("/api/v1/validations/run", json={"session_id": demo["id"]}).json()
    assert result["sequence_findings"] >= 2
    health = client.get(f"/api/v1/sessions/{demo['id']}/capture-health").json()
    assert health["https_verified"] is True
