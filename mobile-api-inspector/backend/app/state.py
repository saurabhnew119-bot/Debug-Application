"""Process-wide singletons shared by the API routers."""
from __future__ import annotations

from app.config import DATA_DIR
from app.proxy.manager import ProxyManager
from app.services.flow_store import FlowStore
from app.websocket.manager import LiveFlowManager

# Both take the directory that contains data/, so MAPI_DATA_DIR relocates capture state with the database.
proxy_manager = ProxyManager(DATA_DIR.parent)
flow_store = FlowStore(DATA_DIR.parent)
live_flows = LiveFlowManager()
