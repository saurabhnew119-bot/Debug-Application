from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.database import SessionLocal
from app.models import FlowRecord
from app.reporting import exporter
from app.schemas import ReportRequest
from app.services.settings import load_settings

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])

MEDIA_TYPES = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".json": "application/json",
    ".html": "text/html",
}


@router.get("")
def list_reports() -> list[dict[str, Any]]:
    return exporter.list_reports()


@router.post("", status_code=201)
def create_report(payload: ReportRequest) -> dict[str, Any]:
    flow_ids = payload.flow_ids
    if payload.action_id:
        with SessionLocal() as db:
            flow_ids = list(db.execute(select(FlowRecord.id).where(
                FlowRecord.session_id == payload.session_id, FlowRecord.action_id == payload.action_id)).scalars())
        if not flow_ids:
            raise HTTPException(status_code=422, detail="That action has no captured requests to export.")
    try:
        path = exporter.generate(payload.session_id, payload.format, load_settings(), flow_ids, payload.table)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"name": path.name, "size_bytes": path.stat().st_size, "download_url": f"/api/v1/reports/{path.name}"}


def _existing(name: str):
    try:
        path = exporter.report_path(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Report not found")
    return path


@router.get("/{name}")
def download_report(name: str, inline: bool = False) -> FileResponse:
    path = _existing(name)
    media_type = MEDIA_TYPES.get(path.suffix, "application/octet-stream")
    # HTML is served inline only on request so the browser can render it; everything else downloads.
    disposition = "inline" if inline and path.suffix == ".html" else "attachment"
    return FileResponse(path, media_type=media_type, filename=path.name, content_disposition_type=disposition,
                        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})


@router.delete("/{name}")
def delete_report(name: str) -> dict[str, Any]:
    _existing(name).unlink()
    return {"deleted": True}
