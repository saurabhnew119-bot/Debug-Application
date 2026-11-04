from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Protocol

from fastapi import WebSocket, WebSocketDisconnect

logger = logging.getLogger("mapi.websocket")


class LiveWebSocket(Protocol):
    async def send_json(self, data: object) -> None: ...


class LiveFlowManager:
    def __init__(self) -> None:
        self._clients: dict[LiveWebSocket, int] = {}

    async def connect(self, websocket: WebSocket, session_id: int) -> None:
        await websocket.accept()
        self._clients[websocket] = session_id

    def disconnect(self, websocket: WebSocket) -> None:
        self._clients.pop(websocket, None)

    async def publish(self, event_type: str, data: dict[str, object], session_id: int | None) -> None:
        """Sends to clients watching session_id; session_id=None broadcasts (proxy and diagnostic events)."""
        message = {
            "version": 1,
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        for websocket, client_session_id in list(self._clients.items()):
            if session_id is not None and client_session_id != session_id:
                continue
            try:
                await websocket.send_json(message)
            except (WebSocketDisconnect, RuntimeError, OSError):
                logger.warning("Removing disconnected live-flow WebSocket client")
                self.disconnect(websocket)
