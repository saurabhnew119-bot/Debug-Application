"""Report generation. Reports contain only stored (already capture-redacted) data, with a second
redaction pass for the configurable keys so a key added after capture still applies to exports.
Files are written only inside REPORTS_DIR with server-generated names.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from sqlalchemy import select

from app.config import REPORTS_DIR
from app.database import SessionLocal
from app.models import FindingRecord, FlowRecord, SessionRecord
from app.services import analytics
from app.services.flow_store import FlowStore
from app.services.settings import AppSettings
from app.services.validation import serialize_finding

ReportFormat = Literal["xlsx", "csv", "json", "html"]
CsvTable = Literal["flows", "findings", "endpoints", "slow"]
REPORT_NAME = re.compile(r"^[A-Za-z0-9._-]{1,160}$")
BASE_SENSITIVE = ("authorization", "cookie", "token", "secret", "password", "api_key", "apikey")
# Excel rejects control characters in cells.
_ILLEGAL_XLSX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class Redactor:
    def __init__(self, keys: list[str]) -> None:
        names = [re.escape(key) for key in (*BASE_SENSITIVE, *keys) if key]
        self.pattern = re.compile("(" + "|".join(names) + ")", re.IGNORECASE)

    def headers(self, headers: dict[str, Any] | None) -> dict[str, Any] | None:
        if headers is None:
            return None
        return {key: "[REDACTED]" if self.pattern.search(key) else value for key, value in headers.items()}

    def body(self, body: str | None) -> str | None:
        if not body:
            return body
        try:
            document = json.loads(body)
        except json.JSONDecodeError:
            return body

        def walk(value: Any) -> Any:
            if isinstance(value, dict):
                return {key: "[REDACTED]" if self.pattern.search(str(key)) else walk(item) for key, item in value.items()}
            if isinstance(value, list):
                return [walk(item) for item in value]
            return value

        return json.dumps(walk(document), ensure_ascii=False)


def report_path(name: str) -> Path:
    """Resolves a report file name inside REPORTS_DIR, rejecting anything that could escape it."""
    if not REPORT_NAME.match(name) or name.startswith("."):
        raise ValueError("Invalid report name.")
    path = (REPORTS_DIR / name).resolve()
    if path.parent != REPORTS_DIR.resolve():
        raise ValueError("Invalid report path.")
    return path


def list_reports() -> list[dict[str, Any]]:
    if not REPORTS_DIR.exists():
        return []
    files = sorted(REPORTS_DIR.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True)
    return [
        {
            "name": item.name,
            "size_bytes": item.stat().st_size,
            "created_at": datetime.fromtimestamp(item.stat().st_mtime, tz=timezone.utc).isoformat(),
        }
        for item in files
        if item.is_file() and REPORT_NAME.match(item.name)
    ]


def _collect(session_id: int, flow_ids: list[int] | None, settings: AppSettings) -> dict[str, Any]:
    redactor = Redactor(settings.extra_redact_keys)
    with SessionLocal() as db:
        session = db.get(SessionRecord, session_id)
        if session is None:
            raise LookupError("Session not found")
        query = select(FlowRecord).where(FlowRecord.session_id == session_id).order_by(FlowRecord.timestamp)
        if flow_ids:
            query = query.where(FlowRecord.id.in_(flow_ids))
        flows = [FlowStore.serialize(row) for row in db.execute(query).scalars()]
        finding_query = select(FindingRecord).where(FindingRecord.session_id == session_id)
        if flow_ids:
            finding_query = finding_query.where(FindingRecord.flow_pk.in_(flow_ids))
        findings = [serialize_finding(row) for row in db.execute(finding_query).scalars()]
        session_info = {
            "id": session.id, "name": session.name, "platform": session.platform, "app_name": session.app_name,
            "app_version": session.app_version, "environment": session.environment, "device_model": session.device_model,
            "os_version": session.os_version, "scenario": session.scenario, "notes": session.notes,
            "is_demo": session.is_demo, "created_at": session.created_at.isoformat() if session.created_at else None,
        }
    for flow in flows:
        flow["request_headers"] = redactor.headers(flow["request_headers"])
        flow["response_headers"] = redactor.headers(flow["response_headers"])
        if settings.export_omit_bodies:
            flow["request_body"] = flow["response_body"] = "[omitted by export settings]"
        else:
            flow["request_body"] = redactor.body(flow["request_body"])
            flow["response_body"] = redactor.body(flow["response_body"])
    for finding in findings:
        evidence = finding.get("evidence") or {}
        if "response_excerpt" in evidence:
            evidence["response_excerpt"] = (
                "[omitted by export settings]" if settings.export_omit_bodies else redactor.body(evidence["response_excerpt"])
            )
    endpoints = analytics.catalog(session_id, settings.normalization)
    if flow_ids:
        selected = set(flow_ids)
        endpoints = [entry for entry in endpoints if selected & set(entry["flow_ids"])]
    slow = [flow for flow in flows if flow["duration_ms"] is not None and flow["duration_ms"] > settings.slow_threshold_ms]
    validation_counts: dict[str, int] = {}
    for flow in flows:
        key = flow["validation_status"] or "NOT_EVALUATED"
        validation_counts[key] = validation_counts.get(key, 0) + 1
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": f"{len(flow_ids)} selected flows" if flow_ids else "complete session",
        "flows": len(flows),
        "endpoints": len(endpoints),
        "findings": len(findings),
        "findings_fail": sum(1 for item in findings if item["status"] == "FAIL"),
        "findings_warning": sum(1 for item in findings if item["status"] == "WARNING"),
        "flow_validation": validation_counts,
        "slow_threshold_ms": settings.slow_threshold_ms,
        "slow_requests": len(slow),
        "capture_categories": analytics.capture_health(session_id)["categories"],
        "redaction": "Capture-time redaction plus export redaction of: "
                     + ", ".join((*BASE_SENSITIVE, *settings.extra_redact_keys)),
    }
    return {"session": session_info, "summary": summary, "endpoints": endpoints, "findings": findings,
            "slow": slow, "flows": flows}


def _frames(data: dict[str, Any]) -> dict[str, pd.DataFrame]:
    flow_columns = ["id", "flow_id", "timestamp", "method", "url", "host", "status_code", "duration_ms",
                    "capture_category", "validation_status", "client_app", "client_address", "action_id",
                    "content_type", "request_size_bytes",
                    "response_size_bytes", "error", "body_note"]
    evidence_columns = flow_columns + ["request_headers", "query_params", "request_body", "response_headers", "response_body"]
    flows = pd.DataFrame(data["flows"], columns=evidence_columns)
    for column in ("request_headers", "response_headers", "query_params"):
        flows[column] = flows[column].map(lambda value: json.dumps(value, ensure_ascii=False) if value is not None else None)
    endpoints = pd.DataFrame([
        {**{key: value for key, value in entry.items() if key != "flow_ids"},
         "status_codes": ", ".join(f"{code}×{count}" for code, count in entry["status_codes"])}
        for entry in data["endpoints"]
    ])
    findings = pd.DataFrame([
        {key: (json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value)
         for key, value in finding.items()}
        for finding in data["findings"]
    ])
    summary_rows = [("Session", data["session"]["name"]), ("Platform", data["session"]["platform"])]
    summary_rows += [(key.replace("_", " ").title(), value) for key, value in data["session"].items()
                     if key not in {"name", "platform", "id"} and value not in (None, "")]
    summary_rows += [(key.replace("_", " ").title(), json.dumps(value) if isinstance(value, (dict, list)) else value)
                     for key, value in data["summary"].items()]
    return {
        "Summary": pd.DataFrame(summary_rows, columns=["Field", "Value"]),
        "Endpoints": endpoints,
        "Findings": findings,
        "Slow APIs": pd.DataFrame(data["slow"], columns=flow_columns),
        "Flows": flows[flow_columns],
        "Evidence": flows,
    }


def _clean_cell(value: Any) -> Any:
    if isinstance(value, str):
        value = _ILLEGAL_XLSX.sub("", value)
        return value[:32000]  # Excel's cell limit is 32,767 characters.
    return value


def generate(session_id: int, fmt: ReportFormat, settings: AppSettings, flow_ids: list[int] | None = None,
             table: CsvTable = "flows") -> Path:
    data = _collect(session_id, flow_ids, settings)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = f"session-{session_id}-{stamp}"
    if fmt == "json":
        path = report_path(f"{base}.json")
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    elif fmt == "csv":
        frames = _frames(data)
        name = {"flows": "Evidence", "findings": "Findings", "endpoints": "Endpoints", "slow": "Slow APIs"}[table]
        path = report_path(f"{base}-{table}.csv")
        frames[name].to_csv(path, index=False, encoding="utf-8-sig")
    elif fmt == "xlsx":
        path = report_path(f"{base}.xlsx")
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            for sheet, frame in _frames(data).items():
                frame = frame.map(_clean_cell) if not frame.empty else frame
                frame.to_excel(writer, sheet_name=sheet, index=False)
                worksheet = writer.sheets[sheet]
                for column in worksheet.columns:
                    width = min(60, max(10, *(len(str(cell.value or "")) for cell in column[:200])))
                    worksheet.column_dimensions[column[0].column_letter].width = width
                worksheet.freeze_panes = "A2"
    else:
        path = report_path(f"{base}.html")
        path.write_text(render_html(data), encoding="utf-8")
    return path


def _table(rows: list[dict[str, Any]], columns: list[str]) -> str:
    if not rows:
        return "<p class='empty'>None recorded.</p>"
    head = "".join(f"<th>{html.escape(column.replace('_', ' '))}</th>" for column in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(row.get(column) if row.get(column) is not None else '—'))}</td>"
                         for column in columns) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render_html(data: dict[str, Any]) -> str:
    session, summary = data["session"], data["summary"]
    esc = html.escape
    meta = "".join(
        f"<div><span>{esc(key.replace('_', ' ').title())}</span><strong>{esc(str(value))}</strong></div>"
        for key, value in session.items() if value not in (None, "") and key != "id"
    )
    cards = "".join(
        f"<div class='card'><span>{label}</span><strong>{value}</strong></div>"
        for label, value in (("Flows", summary["flows"]), ("Endpoints", summary["endpoints"]),
                             ("Findings FAIL", summary["findings_fail"]), ("Findings WARNING", summary["findings_warning"]),
                             (f"Slow (> {summary['slow_threshold_ms']} ms)", summary["slow_requests"]))
    )
    validation = ", ".join(f"{key}: {value}" for key, value in summary["flow_validation"].items()) or "No rules evaluated"
    categories = ", ".join(f"{item['label']}: {item['count']}" for item in summary["capture_categories"]) or "—"
    evidence = "".join(
        f"<details><summary><code>{esc(flow['method'] or 'TLS')}</code> {esc(flow['url'] or '')} — "
        f"{esc(str(flow['status_code'] or flow['error'] or 'no response'))} · flow #{flow['id']}</summary>"
        f"<h4>Request headers</h4><pre>{esc(json.dumps(flow['request_headers'], indent=2))}</pre>"
        f"<h4>Request body</h4><pre>{esc(flow['request_body'] if flow['request_body'] is not None else '(not stored) ' + (flow['body_note'] or ''))}</pre>"
        f"<h4>Response headers</h4><pre>{esc(json.dumps(flow['response_headers'], indent=2))}</pre>"
        f"<h4>Response body</h4><pre>{esc((flow['response_body'] or '')[:20000] if flow['response_body'] is not None else '(not stored) ' + (flow['body_note'] or ''))}</pre>"
        f"</details>"
        for flow in data["flows"][:500]
    )
    findings_rows = [{**finding, "related_flow": finding["flow_id"]} for finding in data["findings"]]
    demo = "<p class='demo'>DEMO DATA — not captured from a device.</p>" if session.get("is_demo") else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>API Report — {esc(session['name'])}</title><style>
body{{font:14px/1.5 system-ui,Segoe UI,sans-serif;margin:0;padding:24px;color:#1b2333;background:#f6f8fb}}
h1{{margin:0 0 4px}}h2{{margin-top:32px;border-bottom:2px solid #dde3ee;padding-bottom:4px}}
.meta{{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:8px;margin:16px 0}}
.meta div,.card{{background:#fff;border:1px solid #dde3ee;border-radius:8px;padding:8px 12px}}
.meta span,.card span{{display:block;color:#5b6678;font-size:12px}}.cards{{display:flex;flex-wrap:wrap;gap:12px}}
.card strong{{font-size:22px}}table{{border-collapse:collapse;width:100%;background:#fff;font-size:12px}}
th,td{{border:1px solid #dde3ee;padding:6px;text-align:left;vertical-align:top;word-break:break-word}}th{{background:#eef2f8}}
pre{{background:#0f172a;color:#e2e8f0;padding:10px;border-radius:6px;overflow:auto;max-height:400px;white-space:pre-wrap}}
details{{background:#fff;border:1px solid #dde3ee;border-radius:6px;margin:6px 0;padding:6px 10px}}
.demo{{background:#fff3cd;padding:8px;border-radius:6px;font-weight:700}}.empty{{color:#5b6678}}.note{{color:#5b6678;font-size:12px}}
</style></head><body>
<h1>Mobile Application Inspector report</h1><p class="note">Generated {esc(summary['generated_at'])} · scope: {esc(summary['scope'])}</p>{demo}
<div class="meta">{meta}</div><div class="cards">{cards}</div>
<p><strong>Flow validation:</strong> {esc(validation)}<br><strong>Capture outcome:</strong> {esc(categories)}</p>
<p class="note">{esc(summary['redaction'])}</p>
<h2>Validation findings</h2>{_table(findings_rows, ["finding_id", "status", "severity", "rule_name", "endpoint", "expected", "actual", "reproducibility", "related_flow", "timestamp"])}
<h2>Endpoint summary</h2>{_table(data['endpoints'], ["endpoint", "calls", "successful", "failed", "latest_status", "avg_ms", "median_ms", "p95_ms", "validation_failures", "last_seen"])}
<h2>Slow APIs (&gt; {summary['slow_threshold_ms']} ms)</h2>{_table(data['slow'], ["id", "timestamp", "method", "url", "status_code", "duration_ms"])}
<h2>Request/response evidence</h2><p class="note">First 500 flows; response bodies truncated to 20,000 characters in this view.</p>{evidence or "<p class='empty'>No flows.</p>"}
</body></html>"""
