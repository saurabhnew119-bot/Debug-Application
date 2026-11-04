from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import String, cast, func, or_, select

from app.database import SessionLocal
from app.models import ActionRecord, FlowRecord
from app.services.clients import classify

logger = logging.getLogger("mapi.flow_store")

STORED_FIELDS = (
    "method", "url", "host", "path", "scheme", "status_code", "duration_ms", "request_headers",
    "response_headers", "query_params", "request_body", "response_body", "request_content_type",
    "request_size_bytes", "response_size_bytes", "body_note", "content_type", "capture_category",
    "http_version", "tls_info", "client_address", "error",
)
SORT_COLUMNS = {
    "timestamp": FlowRecord.timestamp,
    "duration": FlowRecord.duration_ms,
    "status": FlowRecord.status_code,
}


class FlowStore:
    def __init__(self, repo_root: Path) -> None:
        self.capture_path = repo_root / "data" / "proxy-flow-capture.jsonl"
        self._offset = 0
        self._partial_line = b""
        # Serializes ingestion with clear_spool() so no line is lost or read twice.
        self._lock = threading.Lock()

    def ingest_new(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._ingest_new()

    def clear_spool(self) -> bool:
        """Ingests what is left, then empties the capture spool. Call only while the proxy is stopped."""
        with self._lock:
            self._ingest_new()
            if not self.capture_path.exists():
                return False
            self.capture_path.write_bytes(b"")
            self._offset = 0
            self._partial_line = b""
            return True

    def _ingest_new(self) -> list[dict[str, Any]]:
        if not self.capture_path.exists():
            return []
        size = self.capture_path.stat().st_size
        if size < self._offset:
            logger.warning("Capture file was truncated; restarting ingestion from its beginning")
            self._offset = 0
            self._partial_line = b""
        records: list[dict[str, Any]] = []
        with self.capture_path.open("rb") as handle:
            handle.seek(self._offset)
            chunk = handle.read()
            self._offset = handle.tell()
        lines = (self._partial_line + chunk).split(b"\n")
        self._partial_line = lines.pop()
        for raw_line in lines:
            if not raw_line.strip():
                continue
            try:
                item = json.loads(raw_line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                logger.exception("Ignoring malformed proxy capture line at byte offset %s", self._offset)
                continue
            if not isinstance(item, dict) or not item.get("flow_id"):
                logger.error("Ignoring proxy capture record without a flow id")
                continue
            records.append(item)
        return self._save_records(records)

    @staticmethod
    def _save_records(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Persists new records; each returned item gains an "id" (the database primary key)."""
        inserted: list[tuple[dict[str, Any], FlowRecord]] = []
        with SessionLocal() as db:
            actions: dict[int, list[ActionRecord]] = {}
            for item in items:
                existing = db.execute(
                    select(FlowRecord.id).where(FlowRecord.flow_id == str(item["flow_id"]))
                ).scalar_one_or_none()
                if existing is not None:
                    continue
                try:
                    timestamp = datetime.fromisoformat(item["timestamp"])
                    if timestamp.tzinfo is None:
                        timestamp = timestamp.replace(tzinfo=timezone.utc)
                except (KeyError, TypeError, ValueError):
                    timestamp = datetime.now(timezone.utc)
                record = FlowRecord(
                    flow_id=str(item["flow_id"]),
                    session_id=item.get("session_id"),
                    request_body_truncated=bool(item.get("request_body_truncated")),
                    response_body_truncated=bool(item.get("response_body_truncated")),
                    timestamp=timestamp,
                    is_https=bool(item.get("is_https")),
                    **{field: item.get(field) for field in STORED_FIELDS},
                )
                headers = item.get("request_headers") or {}
                agent = item.get("user_agent") or next(
                    (value for key, value in headers.items() if key.lower() == "user-agent"), ""
                )
                record.user_agent = agent
                record.client_app, record.client_platform = classify(agent)
                if record.session_id is not None:
                    if record.session_id not in actions:
                        actions[record.session_id] = list(db.execute(
                            select(ActionRecord).where(ActionRecord.session_id == record.session_id)
                        ).scalars())
                    record.action_id = action_for(actions[record.session_id], timestamp)
                if record.capture_category is None:
                    record.capture_category = (
                        "network_error" if record.error and record.status_code is None
                        else "https_decrypted" if record.is_https else "http"
                    )
                db.add(record)
                inserted.append((item, record))
            if inserted:
                db.commit()
                for item, record in inserted:
                    item["id"] = record.id
        return [item for item, _ in inserted]

    @staticmethod
    def list_flows(
        session_id: int,
        *,
        limit: int = 100,
        offset: int = 0,
        search: str | None = None,
        method: str | None = None,
        status_group: str | None = None,
        host: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        category: str | None = None,
        validation: str | None = None,
        action_id: int | None = None,
        client: str | None = None,
        app: str | None = None,
        sort: str = "timestamp",
        order: str = "desc",
        summary: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        with SessionLocal() as db:
            conditions = [FlowRecord.session_id == session_id]
            if method:
                if method.upper() == "OTHER":
                    conditions.append(FlowRecord.method.not_in(["GET", "POST", "PUT", "PATCH", "DELETE"]))
                else:
                    conditions.append(FlowRecord.method == method.upper())
            if search:
                term = f"%{search.strip()}%"
                conditions.append(or_(
                    FlowRecord.url.ilike(term),
                    FlowRecord.host.ilike(term),
                    FlowRecord.path.ilike(term),
                    FlowRecord.method.ilike(term),
                    cast(FlowRecord.status_code, String).ilike(term),
                    FlowRecord.request_body.ilike(term),
                    FlowRecord.response_body.ilike(term),
                ))
            if status_group == "success":
                conditions.append(FlowRecord.status_code.between(200, 299))
            elif status_group == "redirect":
                conditions.append(FlowRecord.status_code.between(300, 399))
            elif status_group == "client_error":
                conditions.append(FlowRecord.status_code.between(400, 499))
            elif status_group == "server_error":
                conditions.append(FlowRecord.status_code.between(500, 599))
            elif status_group == "network_error":
                conditions.append(FlowRecord.error.is_not(None))
            if host:
                conditions.append(FlowRecord.host == host)
            if since:
                conditions.append(FlowRecord.timestamp >= since)
            if until:
                conditions.append(FlowRecord.timestamp <= until)
            if category:
                conditions.append(FlowRecord.capture_category == category)
            if action_id:
                conditions.append(FlowRecord.action_id == action_id)
            if client:
                conditions.append(FlowRecord.client_address == client)
            if app:
                conditions.append(FlowRecord.client_app == app)
            if validation == "NOT_EVALUATED":
                conditions.append(or_(FlowRecord.validation_status.is_(None), FlowRecord.validation_status == validation))
            elif validation:
                conditions.append(FlowRecord.validation_status == validation)
            total = db.execute(select(func.count(FlowRecord.id)).where(*conditions)).scalar_one()
            column = SORT_COLUMNS.get(sort, FlowRecord.timestamp)
            ordering = column.asc() if order == "asc" else column.desc()
            rows = (
                db.execute(
                    select(FlowRecord).where(*conditions).order_by(ordering, FlowRecord.id.desc()).limit(limit).offset(offset)
                )
                .scalars()
                .all()
            )
            serializer = FlowStore.serialize_summary if summary else FlowStore.serialize
            return [serializer(row) for row in rows], total

    @staticmethod
    def facets(session_id: int) -> dict[str, list[dict[str, Any]]]:
        """Distinct devices and apps in a session, for the Live Traffic filters."""
        with SessionLocal() as db:
            def grouped(column):
                return [
                    {"value": value, "count": count}
                    for value, count in db.execute(
                        select(column, func.count(FlowRecord.id))
                        .where(FlowRecord.session_id == session_id, column.is_not(None), column != "")
                        .group_by(column).order_by(func.count(FlowRecord.id).desc())
                    ).all()
                ]
            return {"devices": grouped(FlowRecord.client_address), "apps": grouped(FlowRecord.client_app)}

    @staticmethod
    def hosts(session_id: int) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            rows = db.execute(
                select(FlowRecord.host, func.count(FlowRecord.id))
                .where(FlowRecord.session_id == session_id)
                .group_by(FlowRecord.host)
                .order_by(func.count(FlowRecord.id).desc())
            ).all()
            return [{"host": host, "count": count} for host, count in rows]

    @staticmethod
    def get_flow(flow_id: int) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.get(FlowRecord, flow_id)
            return FlowStore.serialize(row) if row else None

    @staticmethod
    def serialize_summary(row: FlowRecord) -> dict[str, Any]:
        return {
            "id": row.id,
            "flow_id": row.flow_id,
            "session_id": row.session_id,
            "method": row.method,
            "url": row.url,
            "host": row.host,
            "path": row.path,
            "status_code": row.status_code,
            "duration_ms": row.duration_ms,
            "timestamp": row.timestamp.isoformat() if row.timestamp else None,
            "is_https": row.is_https,
            "capture_category": row.capture_category,
            "content_type": row.content_type,
            "response_size_bytes": row.response_size_bytes,
            "error": row.error,
            "validation_status": row.validation_status,
            "client_address": row.client_address,
            "client_app": row.client_app,
            "client_platform": row.client_platform,
            "action_id": row.action_id,
        }

    @staticmethod
    def serialize(row: FlowRecord) -> dict[str, Any]:
        return {
            **FlowStore.serialize_summary(row),
            "scheme": row.scheme,
            "http_version": row.http_version,
            "request_headers": row.request_headers,
            "response_headers": row.response_headers,
            "query_params": row.query_params,
            "request_body": row.request_body,
            "response_body": row.response_body,
            "request_content_type": row.request_content_type,
            "request_size_bytes": row.request_size_bytes,
            "request_body_truncated": row.request_body_truncated,
            "response_body_truncated": row.response_body_truncated,
            "body_note": row.body_note,
            "tls_info": row.tls_info,
            "user_agent": row.user_agent,
        }


def _naive_utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def action_for(actions: list[ActionRecord], timestamp: datetime) -> int | None:
    """The action whose [started_at, ended_at] window contains the flow's start time (open actions have no end)."""
    moment = _naive_utc(timestamp)
    for action in sorted(actions, key=lambda item: item.started_at, reverse=True):
        start = _naive_utc(action.started_at)
        end = _naive_utc(action.ended_at) if action.ended_at else None
        if start <= moment and (end is None or moment <= end):
            return action.id
    return None
