from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import delete, func, or_, select

from app.database import SessionLocal
from app.models import ActionRecord, FindingRecord, FlowRecord, FlowValidationRecord, SessionRecord
from app.schemas import SessionPayload, SessionUpdate
from app.services import analytics
from app.services.settings import load_settings
from app.state import flow_store, proxy_manager

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])


def serialize_session(record: SessionRecord, flow_count: int | None = None) -> dict[str, Any]:
    return {
        "id": record.id,
        "name": record.name,
        "description": record.description,
        "app_name": record.app_name,
        "platform": record.platform,
        "environment": record.environment,
        "notes": record.notes,
        "scenario": record.scenario,
        "app_version": record.app_version,
        "os_version": record.os_version,
        "device_model": record.device_model,
        "is_demo": record.is_demo,
        "flow_count": flow_count,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


def require_session(session_id: int) -> SessionRecord:
    with SessionLocal() as db:
        record = db.get(SessionRecord, session_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Session not found")
        db.expunge(record)
        return record


@router.post("", status_code=201)
def create_session(payload: SessionPayload) -> dict[str, Any]:
    with SessionLocal() as db:
        record = SessionRecord(**payload.model_dump())
        db.add(record)
        db.commit()
        db.refresh(record)
        return serialize_session(record, 0)


@router.get("")
def list_sessions(q: str | None = Query(default=None, max_length=200)) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        counts = dict(db.execute(select(FlowRecord.session_id, func.count(FlowRecord.id)).group_by(FlowRecord.session_id)).all())
        query = select(SessionRecord).order_by(SessionRecord.created_at.desc())
        if q:
            term = f"%{q.strip()}%"
            query = query.where(or_(*(column.ilike(term) for column in (
                SessionRecord.name, SessionRecord.app_name, SessionRecord.environment, SessionRecord.notes,
                SessionRecord.scenario, SessionRecord.device_model, SessionRecord.app_version,
            ))))
        return [serialize_session(record, counts.get(record.id, 0)) for record in db.execute(query).scalars()]


@router.get("/compare")
def compare(first: int = Query(gt=0), second: int = Query(gt=0)) -> dict[str, Any]:
    require_session(first)
    require_session(second)
    return analytics.compare_sessions(first, second, load_settings().normalization)


@router.get("/{session_id}")
def get_session(session_id: int) -> dict[str, Any]:
    with SessionLocal() as db:
        record = db.get(SessionRecord, session_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Session not found")
        count = db.execute(select(func.count(FlowRecord.id)).where(FlowRecord.session_id == session_id)).scalar_one()
        return serialize_session(record, count)


@router.patch("/{session_id}")
def update_session(session_id: int, payload: SessionUpdate) -> dict[str, Any]:
    with SessionLocal() as db:
        record = db.get(SessionRecord, session_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Session not found")
        for key, value in payload.model_dump(exclude_unset=True).items():
            setattr(record, key, value)
        db.commit()
        db.refresh(record)
        return serialize_session(record)


def _wipe_session(session_id: int) -> int:
    """Deletes a session with its flows, validation results, findings and actions. Returns flows deleted."""
    with SessionLocal() as db:
        record = db.get(SessionRecord, session_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Session not found")
        flows = db.execute(delete(FlowRecord).where(FlowRecord.session_id == session_id)).rowcount
        db.execute(delete(FlowValidationRecord).where(FlowValidationRecord.session_id == session_id))
        db.execute(delete(FindingRecord).where(FindingRecord.session_id == session_id))
        db.execute(delete(ActionRecord).where(ActionRecord.session_id == session_id))
        db.delete(record)
        db.commit()
    return flows


@router.delete("/{session_id}")
def delete_session(session_id: int) -> dict[str, Any]:
    status = proxy_manager.status()
    if status["running"] and status["session_id"] == session_id:
        raise HTTPException(status_code=409, detail="Stop the proxy before deleting the session it is capturing into.")
    return {"deleted": True, "flows_deleted": _wipe_session(session_id)}


@router.post("/{session_id}/end")
def end_session(session_id: int) -> dict[str, Any]:
    """Closes a session: stops the proxy if it captures into it, deletes the session's captured data, and
    clears the proxy log and capture spool when no other capture is running. Exported reports are kept."""
    require_session(session_id)
    status = proxy_manager.status()
    proxy_stopped = False
    if status["running"] and status["session_id"] == session_id:
        try:
            proxy_manager.stop()
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail=f"Could not stop the proxy; nothing was deleted: {exc}") from exc
        proxy_stopped = True
    # Pull in records still in the spool so they are deleted now instead of reappearing later.
    flow_store.ingest_new()
    flows_deleted = _wipe_session(session_id)
    files_cleared = not proxy_manager.status()["running"]
    if files_cleared:
        flow_store.clear_spool()
        proxy_manager.clear_logs()
    return {
        "ended": True,
        "proxy_stopped": proxy_stopped,
        "flows_deleted": flows_deleted,
        "log_files_cleared": files_cleared,
        "note": None if files_cleared else
        "Another session is still capturing, so the shared proxy log and capture file were not cleared.",
    }


@router.get("/{session_id}/catalog")
def session_catalog(session_id: int, strategy: str | None = Query(default=None, pattern="^(exact|smart)$")) -> list[dict[str, Any]]:
    require_session(session_id)
    return analytics.catalog(session_id, strategy or load_settings().normalization)


@router.get("/{session_id}/analytics")
def session_analytics(session_id: int) -> dict[str, Any]:
    require_session(session_id)
    settings = load_settings()
    return analytics.dashboard(session_id, settings.slow_threshold_ms, settings.normalization)


@router.get("/{session_id}/capture-health")
def session_capture_health(session_id: int) -> dict[str, Any]:
    require_session(session_id)
    return analytics.capture_health(session_id)
