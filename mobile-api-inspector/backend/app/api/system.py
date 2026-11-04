from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import delete, select

from app.config import DATA_DIR, DATABASE_PATH, LOGS_DIR, PROXY_PORT
from app.database import SessionLocal
from app.models import FindingRecord, FlowRecord, FlowValidationRecord, SessionRecord
from app.proxy.manager import private_ipv4_addresses
from app.schemas import ProxyStartPayload, PurgeRequest
from app.api.sessions import require_session, serialize_session
from app.services.settings import AppSettings, load_settings, save_settings
from app.state import proxy_manager

router = APIRouter(tags=["system"])

CA_CERT = DATA_DIR / "mitmproxy" / "mitmproxy-ca-cert.pem"


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "mobile-application-inspector-backend"}


@router.get("/api/v1/health")
def api_health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/v1/network")
def network_info() -> dict[str, object]:
    return {
        "addresses": private_ipv4_addresses(),
        "proxy_port_default": PROXY_PORT,
        "dashboard_api_bound_to_loopback": True,
        "proxy_listener_exposure": "Private LAN interface only; not a wildcard listener.",
    }


@router.get("/api/v1/settings")
def get_settings() -> dict[str, Any]:
    return load_settings().model_dump()


@router.put("/api/v1/settings")
def put_settings(payload: AppSettings) -> dict[str, Any]:
    return save_settings(payload).model_dump()


# ---- proxy -------------------------------------------------------------------------------------

@router.get("/api/v1/proxy/status", tags=["proxy"])
def proxy_status() -> dict[str, Any]:
    return proxy_manager.status()


@router.post("/api/v1/proxy/start", tags=["proxy"])
def proxy_start(payload: ProxyStartPayload) -> dict[str, Any]:
    require_session(payload.session_id)
    try:
        return proxy_manager.start(payload.host, payload.port, payload.session_id, load_settings().extra_redact_keys)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/v1/proxy/stop", tags=["proxy"])
def proxy_stop() -> dict[str, Any]:
    try:
        return proxy_manager.stop()
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/api/v1/proxy/restart", tags=["proxy"])
def proxy_restart(payload: ProxyStartPayload) -> dict[str, Any]:
    proxy_stop()
    return proxy_start(payload)


@router.get("/api/v1/proxy/logs", tags=["proxy"])
def proxy_logs() -> dict[str, str]:
    return {"text": proxy_manager.read_logs()}


@router.get("/api/v1/proxy/ca-certificate", tags=["proxy"])
def ca_certificate() -> FileResponse:
    """The public CA certificate only. The private key (mitmproxy-ca.pem / .p12) is never served."""
    if not CA_CERT.is_file():
        raise HTTPException(status_code=404, detail="The CA is created the first time the proxy starts.")
    return FileResponse(CA_CERT, media_type="application/x-pem-file", filename="mitmproxy-ca-cert.pem")


# ---- diagnostics -------------------------------------------------------------------------------

def _network_profiles() -> list[dict[str, Any]] | str:
    """Windows network category (Public/Private) decides whether a Private firewall rule applies."""
    powershell = shutil.which("powershell.exe")
    if not powershell:
        return "PowerShell not available"
    try:
        result = subprocess.run(
            [powershell, "-NoProfile", "-NonInteractive", "-Command",
             "Get-NetConnectionProfile | Select-Object InterfaceAlias,NetworkCategory,Name | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=8, shell=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        data = json.loads(result.stdout or "[]")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        return f"Could not read network profiles: {exc}"
    items = data if isinstance(data, list) else [data]
    categories = {0: "Public", 1: "Private", 2: "DomainAuthenticated"}
    return [
        {"interface": item.get("InterfaceAlias"), "network": item.get("Name"),
         "category": categories.get(item.get("NetworkCategory"), str(item.get("NetworkCategory")))}
        for item in items
    ]


@router.get("/api/v1/diagnostics")
def diagnostics() -> dict[str, Any]:
    try:
        import mitmproxy.version as mitm_version

        mitm = mitm_version.VERSION
    except ImportError:
        mitm = None
    mitmdump = Path(sys.prefix) / "Scripts" / "mitmdump.exe"
    profiles = _network_profiles()
    checks = [
        {"name": "Python", "ok": sys.version_info >= (3, 12), "detail": platform.python_version()},
        {"name": "mitmproxy package", "ok": mitm is not None, "detail": mitm or "not installed"},
        {"name": "mitmdump executable", "ok": mitmdump.exists() or shutil.which("mitmdump") is not None,
         "detail": str(mitmdump if mitmdump.exists() else shutil.which("mitmdump"))},
        {"name": "Private LAN address", "ok": bool(private_ipv4_addresses()),
         "detail": ", ".join(private_ipv4_addresses()) or "none found - connect the PC to Wi-Fi/LAN"},
        {"name": "Proxy CA generated", "ok": CA_CERT.is_file(),
         "detail": "present" if CA_CERT.is_file() else "created on first proxy start"},
        {"name": "Database", "ok": DATABASE_PATH.exists(),
         "detail": f"{DATABASE_PATH} ({DATABASE_PATH.stat().st_size // 1024} KiB)" if DATABASE_PATH.exists() else "missing"},
    ]
    if isinstance(profiles, list):
        public = [item for item in profiles if item["category"] == "Public"]
        checks.append({
            "name": "Windows network category",
            "ok": not public,
            "detail": ", ".join(f"{item['network']} ({item['interface']}): {item['category']}" for item in profiles)
            + (" - a Private-profile firewall rule does not apply on Public networks." if public else ""),
        })
    return {
        "checks": checks,
        "proxy": proxy_manager.status(),
        "settings": load_settings().model_dump(),
        "firewall_commands": {
            "allow": f'New-NetFirewallRule -DisplayName "Mobile Application Inspector (private LAN)" -Direction Inbound '
                     f'-Action Allow -Protocol TCP -LocalPort {PROXY_PORT} -Profile Private -RemoteAddress LocalSubnet',
            "remove": 'Remove-NetFirewallRule -DisplayName "Mobile Application Inspector (private LAN)"',
        },
    }


@router.get("/api/v1/diagnostics/logs")
def diagnostic_logs(source: str = Query(default="backend", pattern="^(backend|proxy)$"),
                    max_bytes: int = Query(default=32000, ge=1000, le=500000)) -> dict[str, str]:
    if source == "proxy":
        return {"text": proxy_manager.read_logs(max_bytes)}
    path = LOGS_DIR / "backend.log"
    if not path.exists():
        return {"text": ""}
    with path.open("rb") as handle:
        handle.seek(max(0, path.stat().st_size - max_bytes))
        return {"text": handle.read().decode("utf-8", errors="replace")}


@router.post("/api/v1/maintenance/purge")
def purge(payload: PurgeRequest) -> dict[str, Any]:
    """Retention: deletes flows (and their results/findings) older than N days. Sessions are kept."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=payload.older_than_days)).replace(tzinfo=None)
    with SessionLocal() as db:
        ids = list(db.execute(select(FlowRecord.id).where(FlowRecord.timestamp < cutoff)).scalars())
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            db.execute(delete(FlowValidationRecord).where(FlowValidationRecord.flow_pk.in_(chunk)))
            db.execute(delete(FindingRecord).where(FindingRecord.flow_pk.in_(chunk)))
            db.execute(delete(FlowRecord).where(FlowRecord.id.in_(chunk)))
        db.commit()
    return {"flows_deleted": len(ids), "cutoff": cutoff.isoformat()}


# ---- demo data ---------------------------------------------------------------------------------

@router.post("/api/v1/demo-session", status_code=201)
def create_demo_session() -> dict[str, Any]:
    """Synthetic data for trying the UI without a device. Clearly flagged is_demo and hosted on example.invalid."""
    now = datetime.now(timezone.utc)
    samples = [
        ("GET", "/v1/profile", 200, 120, {"id": 7, "name": "Demo User", "plan": "PRO"}),
        ("GET", "/v1/orders/1001", 200, 340, {"id": 1001, "status": "SHIPPED", "items": [{"sku": "A1", "qty": 1}]}),
        ("GET", "/v1/orders/1002", 200, 2900, {"id": 1002, "status": "UNKNOWN_STATE", "items": []}),
        ("POST", "/v1/cart", 201, 210, {"cart_id": "c-1", "count": 1}),
        ("POST", "/v1/cart", 201, 190, {"cart_id": "c-1", "count": 2}),
        ("GET", "/v1/recommendations", 500, 800, {"error": "upstream timeout"}),
        ("GET", "/v1/recommendations", 503, 1200, {"error": "unavailable"}),
        ("DELETE", "/v1/cart/items/9", 204, 95, None),
    ]
    with SessionLocal() as db:
        session = SessionRecord(name=f"DEMO data {datetime.now():%Y-%m-%d %H:%M}", platform="ios", is_demo=True,
                                app_name="Demo (synthetic)", environment="demo",
                                notes="Synthetic sample data generated by the tool. Not captured from any device.")
        db.add(session)
        db.flush()
        for index, (method, path, status, duration, body) in enumerate(samples):
            text = json.dumps(body) if body is not None else ""
            request_body = json.dumps({"sku": "A1", "qty": 1}) if method == "POST" else None
            db.add(FlowRecord(
                flow_id=f"demo-{uuid.uuid4()}", session_id=session.id, method=method,
                url=f"https://api.example.invalid{path}", host="api.example.invalid", path=path, scheme="https",
                status_code=status, duration_ms=duration, http_version="HTTP/1.1",
                request_headers={"Accept": "application/json", "Authorization": "[REDACTED]"},
                response_headers={"Content-Type": "application/json"} if body is not None else {},
                query_params=[], request_body=request_body,
                request_content_type="application/json" if request_body else None,
                response_body=text, request_size_bytes=len(request_body or ""), response_size_bytes=len(text),
                content_type="application/json" if body is not None else None,
                timestamp=(now + timedelta(milliseconds=600 * index)).replace(tzinfo=None),
                is_https=True, capture_category="https_decrypted", client_address="demo",
            ))
        db.commit()
        db.refresh(session)
        return serialize_session(session, len(samples))
