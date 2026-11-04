from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.database import SessionLocal
from app.models import FindingRecord
from app.services.validation import flow_validations, serialize_finding
from app.state import flow_store

router = APIRouter(prefix="/api/v1/flows", tags=["flows"])


def _utc(value: datetime | None) -> datetime | None:
    """Timestamps are stored as naive UTC in SQLite, so filters are converted the same way."""
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc)
    return value.replace(tzinfo=None)


@router.get("")
def list_flows(
    session_id: int = Query(gt=0),
    limit: int = Query(default=100, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None, max_length=300),
    method: str | None = Query(default=None, max_length=16),
    status_group: str | None = Query(
        default=None, pattern="^(success|redirect|client_error|server_error|network_error)$"
    ),
    host: str | None = Query(default=None, max_length=255),
    since: datetime | None = None,
    until: datetime | None = None,
    category: str | None = Query(
        default=None, pattern="^(http|https_decrypted|tls_client_rejected|tls_passthrough|tls_upstream_failed|network_error)$"
    ),
    validation: str | None = Query(default=None, pattern="^(PASS|FAIL|WARNING|NOT_EVALUATED)$"),
    action_id: int | None = Query(default=None, gt=0),
    client: str | None = Query(default=None, max_length=64, description="Device IP address"),
    app: str | None = Query(default=None, max_length=255, description="Client app label derived from User-Agent"),
    sort: Literal["timestamp", "duration", "status"] = "timestamp",
    order: Literal["asc", "desc"] = "desc",
    summary: bool = False,
) -> dict[str, Any]:
    rows, total = flow_store.list_flows(
        session_id,
        limit=limit,
        offset=offset,
        search=search,
        method=method,
        status_group=status_group,
        host=host,
        since=_utc(since),
        until=_utc(until),
        category=category,
        validation=validation,
        action_id=action_id,
        client=client,
        app=app,
        sort=sort,
        order=order,
        summary=summary,
    )
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


@router.get("/hosts")
def flow_hosts(session_id: int = Query(gt=0)) -> list[dict[str, Any]]:
    return flow_store.hosts(session_id)


@router.get("/facets")
def flow_facets(session_id: int = Query(gt=0)) -> dict[str, list[dict[str, Any]]]:
    """Devices (IP) and client apps (User-Agent heuristic) seen in the session."""
    return flow_store.facets(session_id)


@router.get("/{flow_id}")
def get_flow(flow_id: int) -> dict[str, Any]:
    row = flow_store.get_flow(flow_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Flow not found")
    with SessionLocal() as db:
        findings = db.execute(select(FindingRecord).where(FindingRecord.flow_pk == flow_id)).scalars().all()
        row["findings"] = [serialize_finding(finding) for finding in findings]
    row["validations"] = flow_validations(flow_id)
    return row
