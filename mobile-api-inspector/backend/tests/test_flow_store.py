from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.database import SessionLocal, init_db
from app.models import FlowRecord, SessionRecord
from app.services.flow_store import FlowStore


def test_capture_spool_ingestion_is_session_bound_and_idempotent(tmp_path: Path) -> None:
    init_db()
    flow_id = f"pytest-{uuid.uuid4()}"
    with SessionLocal() as db:
        session = SessionRecord(name=f"test-{flow_id}")
        db.add(session)
        db.commit()
        db.refresh(session)
        session_id = session.id

    store = FlowStore(tmp_path)
    store.capture_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "flow_id": flow_id,
        "session_id": session_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "method": "GET",
        "url": "http://example.test/health",
        "host": "example.test",
        "path": "/health",
        "scheme": "http",
        "status_code": 200,
        "duration_ms": 12,
        "request_headers": {"Authorization": "[REDACTED]"},
        "response_headers": {"Content-Type": "application/json"},
        "request_body": None,
        "response_body": '{"ok":true}',
        "request_size_bytes": 0,
        "response_size_bytes": 11,
        "request_body_truncated": False,
        "response_body_truncated": False,
        "content_type": "application/json",
        "is_https": False,
        "error": None,
    }
    store.capture_path.write_text(json.dumps(record) + "\n", encoding="utf-8")

    try:
        inserted = store.ingest_new()
        repeated = store.ingest_new()
        rows, total = store.list_flows(session_id)
        assert len(inserted) == 1
        assert repeated == []
        assert total >= 1
        assert any(row["flow_id"] == flow_id and row["session_id"] == session_id for row in rows)
    finally:
        with SessionLocal() as db:
            db.query(FlowRecord).filter(FlowRecord.flow_id == flow_id).delete()
            db.query(SessionRecord).filter(SessionRecord.id == session_id).delete()
            db.commit()
