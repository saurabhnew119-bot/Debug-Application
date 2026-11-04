from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.orm import Session

from app.api.sessions import require_session
from app.database import SessionLocal
from app.models import ActionRecord, FlowRecord

router = APIRouter(prefix="/api/v1", tags=["actions"])


class ActionStart(BaseModel):
    name: str = Field(min_length=1, max_length=255)


def _now() -> datetime:
    # Stored naive UTC, like flow timestamps, so windows compare directly in SQLite.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _serialize(action: ActionRecord, flows: int = 0, failures: int = 0) -> dict[str, Any]:
    return {
        "id": action.id,
        "session_id": action.session_id,
        "name": action.name,
        "started_at": action.started_at.isoformat(),
        "ended_at": action.ended_at.isoformat() if action.ended_at else None,
        "active": action.ended_at is None,
        "flow_count": flows,
        "failures": failures or 0,
    }


def _close(db: Session, action: ActionRecord) -> None:
    action.ended_at = _now()
    # Tag flows already stored whose start falls in the window (normally done during ingestion).
    db.execute(
        update(FlowRecord)
        .where(FlowRecord.session_id == action.session_id, FlowRecord.action_id.is_(None),
               FlowRecord.timestamp >= action.started_at, FlowRecord.timestamp <= action.ended_at)
        .values(action_id=action.id)
    )


@router.get("/sessions/{session_id}/actions")
def list_actions(session_id: int) -> list[dict[str, Any]]:
    require_session(session_id)
    failed = case((or_(FlowRecord.status_code >= 400, FlowRecord.status_code.is_(None)), 1), else_=0)
    with SessionLocal() as db:
        counts = {
            action_id: (total, failures)
            for action_id, total, failures in db.execute(
                select(FlowRecord.action_id, func.count(FlowRecord.id), func.sum(failed))
                .where(FlowRecord.session_id == session_id, FlowRecord.action_id.is_not(None))
                .group_by(FlowRecord.action_id)
            ).all()
        }
        actions = db.execute(
            select(ActionRecord).where(ActionRecord.session_id == session_id).order_by(ActionRecord.started_at.desc())
        ).scalars()
        return [_serialize(action, *counts.get(action.id, (0, 0))) for action in actions]


@router.post("/sessions/{session_id}/actions", status_code=201)
def start_action(session_id: int, payload: ActionStart) -> dict[str, Any]:
    """Starts an action window. Any action still open in the session is stopped first."""
    require_session(session_id)
    with SessionLocal() as db:
        for open_action in db.execute(
            select(ActionRecord).where(ActionRecord.session_id == session_id, ActionRecord.ended_at.is_(None))
        ).scalars():
            _close(db, open_action)
        action = ActionRecord(session_id=session_id, name=payload.name.strip(), started_at=_now())
        db.add(action)
        db.commit()
        db.refresh(action)
        return _serialize(action)


@router.post("/actions/{action_id}/stop")
def stop_action(action_id: int) -> dict[str, Any]:
    with SessionLocal() as db:
        action = db.get(ActionRecord, action_id)
        if action is None:
            raise HTTPException(status_code=404, detail="Action not found")
        if action.ended_at is None:
            _close(db, action)
            db.commit()
            db.refresh(action)
        count = db.execute(select(func.count(FlowRecord.id)).where(FlowRecord.action_id == action_id)).scalar_one()
        return _serialize(action, count)


@router.delete("/actions/{action_id}")
def delete_action(action_id: int) -> dict[str, Any]:
    """Removes the marker only; its flows stay in the session, untagged."""
    with SessionLocal() as db:
        action = db.get(ActionRecord, action_id)
        if action is None:
            raise HTTPException(status_code=404, detail="Action not found")
        db.execute(update(FlowRecord).where(FlowRecord.action_id == action_id).values(action_id=None))
        db.delete(action)
        db.commit()
    return {"deleted": True}
