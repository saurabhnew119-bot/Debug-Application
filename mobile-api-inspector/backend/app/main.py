from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from logging.handlers import RotatingFileHandler
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import actions, flows, reports, rules, sessions, system
from app.config import DASHBOARD_ORIGINS, LOGS_DIR
from app.database import SessionLocal, init_db
from app.models import SessionRecord
from app.schemas import ProxyStartPayload, SessionPayload  # noqa: F401  (re-exported for tests/clients)
from app.security.middleware import LocalOnlyMiddleware, is_loopback
from app.services.settings import load_settings
from app.services.validation import validate_new_flow_ids
from app.state import flow_store, live_flows, proxy_manager


def _configure_logging() -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if any(isinstance(handler, RotatingFileHandler) for handler in root.handlers):
        return
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    file_handler = RotatingFileHandler(LOGS_DIR / "backend.log", maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)
    if not any(type(handler) is logging.StreamHandler for handler in root.handlers):
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        root.addHandler(console)
    root.setLevel(logging.INFO)


_configure_logging()
logger = logging.getLogger("mapi.api")


async def ingest_capture_file() -> None:
    last_proxy_state: tuple[object, ...] | None = None
    while True:
        try:
            records = await asyncio.to_thread(flow_store.ingest_new)
            settings = load_settings()
            if records and settings.auto_validate:
                await asyncio.to_thread(validate_new_flow_ids, [record["id"] for record in records], settings.normalization)
            for record in records:
                stored = await asyncio.to_thread(flow_store.get_flow, record["id"])
                if stored is None or record.get("session_id") is None:
                    continue
                await live_flows.publish(
                    "flow.created",
                    {key: stored[key] for key in (
                        "id", "flow_id", "session_id", "method", "url", "host", "path", "status_code", "duration_ms",
                        "timestamp", "error", "is_https", "capture_category", "content_type", "response_size_bytes",
                        "validation_status", "client_address", "client_app", "client_platform", "action_id",
                    )},
                    int(record["session_id"]),
                )
            status = await asyncio.to_thread(proxy_manager.status)
            state = (status["status"], status["session_id"], status["error"])
            if state != last_proxy_state:
                if last_proxy_state is not None:
                    await live_flows.publish("proxy.status", status, None)
                last_proxy_state = state
        except Exception:
            logger.exception("Live capture ingestion failed")
            await live_flows.publish(
                "diagnostic.error",
                {"message": "The capture file could not be ingested; check backend logs and disk permissions."},
                None,
            )
        await asyncio.sleep(0.35)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    ingestion_task = asyncio.create_task(ingest_capture_file())
    try:
        yield
    finally:
        ingestion_task.cancel()
        with suppress(asyncio.CancelledError):
            await ingestion_task
        await asyncio.to_thread(proxy_manager.stop)


app = FastAPI(
    title="Mobile Application Inspector API",
    version="1.0.0",
    description="Local-only API for capturing, inspecting and validating mobile app traffic routed through mitmproxy.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=DASHBOARD_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)
app.add_middleware(LocalOnlyMiddleware)
for module in (system, sessions, actions, flows, rules, reports):
    app.include_router(module.router)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [
        {"field": ".".join(str(part) for part in error.get("loc", [])[1:]), "message": error.get("msg")}
        for error in exc.errors()
    ]
    summary = "; ".join(f"{error['field'] or 'body'}: {error['message']}" for error in errors)
    return JSONResponse(status_code=422, content={"detail": summary or "Invalid request", "errors": errors})


@app.websocket("/api/v1/ws/live")
async def live_flow_websocket(websocket: WebSocket, session_id: int) -> None:
    """Event envelope: {"version": 1, "type": "...", "timestamp": ISO-8601, "data": {...}}.

    Types: flow.created, proxy.status, diagnostic.error.
    """
    origin = websocket.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        if f"{parsed.scheme}://{parsed.netloc}" not in DASHBOARD_ORIGINS:
            await websocket.close(code=1008, reason="Dashboard WebSocket is local-only.")
            return
    if not is_loopback(websocket.client.host if websocket.client else None):
        await websocket.close(code=1008, reason="Dashboard WebSocket is local-only.")
        return
    with SessionLocal() as db:
        if db.get(SessionRecord, session_id) is None:
            await websocket.close(code=1008, reason="Session not found.")
            return
    await live_flows.connect(websocket, session_id)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        live_flows.disconnect(websocket)
