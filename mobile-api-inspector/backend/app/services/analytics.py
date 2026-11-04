"""Catalog and chart data. Everything is computed from stored flow records only."""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import select

from app.database import SessionLocal
from app.models import FindingRecord, FlowRecord
from app.services.endpoints import endpoint_key, normalize_path

# Below this many timed samples a 95th percentile is not meaningful and is reported as null.
P95_MIN_SAMPLES = 20

CATEGORY_LABELS = {
    "http": "Plain HTTP captured",
    "https_decrypted": "HTTPS decrypted",
    "tls_client_rejected": "TLS refused by device/app (metadata only)",
    "tls_passthrough": "TLS passthrough - app kept working, not decrypted (metadata only)",
    "tls_upstream_failed": "Upstream TLS failure",
    "network_error": "Network error / no response",
}


def _p95(values: list[int]) -> float | None:
    if len(values) < P95_MIN_SAMPLES:
        return None
    return statistics.quantiles(values, n=20, method="inclusive")[18]


def _session_flows(session_id: int) -> list[FlowRecord]:
    with SessionLocal() as db:
        return list(db.execute(
            select(FlowRecord).where(FlowRecord.session_id == session_id).order_by(FlowRecord.timestamp)
        ).scalars().all())


def _failure(flow: FlowRecord) -> bool:
    return (flow.status_code or 0) >= 400 or (flow.status_code is None and flow.error is not None)


def catalog(session_id: int, strategy: str = "smart") -> list[dict[str, Any]]:
    flows = [flow for flow in _session_flows(session_id) if flow.method]
    with SessionLocal() as db:
        finding_counts = Counter(
            flow_pk for flow_pk in db.execute(
                select(FindingRecord.flow_pk).where(FindingRecord.session_id == session_id, FindingRecord.kind == "rule")
            ).scalars()
        )
    groups: dict[str, list[FlowRecord]] = defaultdict(list)
    for flow in flows:
        groups[endpoint_key(flow.method, flow.host, flow.path, strategy)].append(flow)
    entries = []
    for key, items in groups.items():
        durations = [flow.duration_ms for flow in items if flow.duration_ms is not None]
        statuses = Counter(str(flow.status_code) if flow.status_code is not None else "no response" for flow in items)
        latest = max(items, key=lambda flow: flow.timestamp)
        entries.append({
            "endpoint": key,
            "method": items[0].method,
            "host": items[0].host,
            "path": normalize_path(items[0].path, strategy),
            "calls": len(items),
            "successful": sum(1 for flow in items if flow.status_code is not None and flow.status_code < 400),
            "failed": sum(1 for flow in items if _failure(flow)),
            "latest_status": latest.status_code,
            "avg_ms": round(statistics.fmean(durations), 1) if durations else None,
            "median_ms": statistics.median(durations) if durations else None,
            "p95_ms": _p95(durations),
            "timed_samples": len(durations),
            "status_codes": statuses.most_common(5),
            "validation_failures": sum(finding_counts.get(flow.id, 0) for flow in items),
            "last_seen": latest.timestamp.isoformat(),
            "flow_ids": [flow.id for flow in items][-50:],
        })
    return sorted(entries, key=lambda entry: entry["calls"], reverse=True)


def capture_health(session_id: int) -> dict[str, Any]:
    flows = _session_flows(session_id)
    counts = Counter(flow.capture_category or "unknown" for flow in flows)
    rejected_hosts = Counter(flow.host for flow in flows if flow.capture_category == "tls_client_rejected")
    undecoded = sum(1 for flow in flows if flow.body_note and "not valid UTF-8" in flow.body_note)
    devices = Counter(flow.client_address for flow in flows if flow.client_address)
    causes = []
    if counts.get("tls_client_rejected"):
        if counts.get("https_decrypted"):
            causes.append(
                "Some HTTPS hosts were decrypted while others refused the proxy certificate. The CA is trusted, "
                "so refusing hosts most likely use certificate pinning or custom trust logic. Use an owner-approved "
                "test build for those hosts; this tool does not bypass pinning."
            )
        else:
            causes.append(
                "No HTTPS traffic was decrypted and the device refused the proxy certificate. iOS: install the "
                "mitmproxy profile AND enable full trust (Settings > General > About > Certificate Trust Settings). "
                "Android: install it as a CA certificate (Settings > Security > Encryption & credentials); note that "
                "apps targeting Android 7+ ignore user-installed CAs unless their debug/QA build allows them. If trust "
                "is in place, the app may pin certificates."
            )
    if any(flow.client_platform == "android" for flow in flows) and counts.get("tls_client_rejected"):
        causes.append(
            "Android traffic is being refused: most Android apps only trust user-installed CAs in builds whose "
            "network_security_config allows it. Ask the app owner for such a debug/QA build; browsers like Chrome "
            "do trust the user CA, so they can still be used to verify the setup."
        )
    if counts.get("tls_passthrough"):
        causes.append(
            "Some connections were tunnelled without interception (TLS passthrough) because the device had already "
            "refused the proxy certificate for that host. The app keeps working, but only host, time and device IP are "
            "recorded for those calls. To capture their content you need a build that trusts the proxy CA (user CA "
            "allowed via network_security_config, pinning disabled) or a rooted device/emulator with the CA in the "
            "system store; then restart the proxy so interception is attempted again."
        )
    if not flows:
        causes.append(
            "Nothing captured yet. Confirm the device's Wi-Fi proxy points to the PC LAN address and port, the "
            "proxy is running for this session, and Windows Firewall allows the port on the Private profile."
        )
    elif counts.get("http", 0) + counts.get("https_decrypted", 0) == 0:
        causes.append("Only failures were recorded. Open a plain HTTP page (e.g. http://neverssl.com) in the device "
                      "browser to confirm routing.")
    return {
        "total": len(flows),
        "categories": [
            {"category": key, "label": CATEGORY_LABELS.get(key, key), "count": value} for key, value in counts.most_common()
        ],
        "tls_rejected_hosts": rejected_hosts.most_common(20),
        "undecodable_bodies": undecoded,
        "client_addresses": devices.most_common(10),
        "client_apps": Counter(flow.client_app for flow in flows if flow.client_app).most_common(15),
        "platforms": dict(Counter(flow.client_platform for flow in flows if flow.client_platform)),
        "https_verified": counts.get("https_decrypted", 0) > 0,
        "likely_causes": causes,
        "limitations": [
            "Traffic that bypasses the Wi-Fi HTTP proxy (VPNs, apps ignoring system proxy, cellular data) never reaches this tool.",
            "HTTP/3 (QUIC over UDP) is not proxied; apps usually fall back to TCP when QUIC is blocked.",
            "A hostname does not prove which app sent a request; other apps on the device use the same proxy. "
            "The app label comes from the User-Agent header, which apps set themselves.",
        ],
    }


def dashboard(session_id: int, slow_threshold_ms: int, strategy: str = "smart") -> dict[str, Any]:
    flows = _session_flows(session_id)
    http_flows = [flow for flow in flows if flow.method]
    traffic: Counter[str] = Counter()
    for flow in flows:
        traffic[flow.timestamp.strftime("%Y-%m-%dT%H:%M")] += 1
    status_groups: Counter[str] = Counter()
    for flow in flows:
        code = flow.status_code
        status_groups[
            "No response" if code is None else f"{code // 100}xx"
        ] += 1
    buckets = [(0, 100), (100, 300), (300, 1000), (1000, 3000), (3000, None)]
    durations = [flow.duration_ms for flow in http_flows if flow.duration_ms is not None]
    histogram = [
        {"bucket": f"{low}-{high} ms" if high else f">{low} ms",
         "count": sum(1 for value in durations if value >= low and (high is None or value < high))}
        for low, high in buckets
    ]
    entries = catalog(session_id, strategy)
    validation = Counter(flow.validation_status or "NOT_EVALUATED" for flow in http_flows)
    with SessionLocal() as db:
        findings = db.execute(select(FindingRecord.status).where(FindingRecord.session_id == session_id)).scalars().all()
    return {
        "totals": {
            "flows": len(flows),
            "http_flows": len(http_flows),
            "endpoints": len(entries),
            "failures": sum(1 for flow in flows if _failure(flow)),
            "slow": sum(1 for value in durations if value > slow_threshold_ms),
            "findings": len(findings),
            "median_ms": statistics.median(durations) if durations else None,
            "p95_ms": _p95(durations),
        },
        "slow_threshold_ms": slow_threshold_ms,
        "traffic_over_time": [{"minute": key, "count": value} for key, value in sorted(traffic.items())],
        "status_distribution": [{"group": key, "count": value} for key, value in sorted(status_groups.items())],
        "duration_histogram": histogram,
        "slowest_endpoints": [
            {"endpoint": entry["endpoint"], "median_ms": entry["median_ms"], "calls": entry["calls"]}
            for entry in sorted((entry for entry in entries if entry["median_ms"] is not None),
                                key=lambda entry: entry["median_ms"], reverse=True)[:10]
        ],
        "failing_endpoints": [
            {"endpoint": entry["endpoint"], "failed": entry["failed"], "calls": entry["calls"]}
            for entry in sorted((entry for entry in entries if entry["failed"]), key=lambda entry: entry["failed"], reverse=True)[:10]
        ],
        "validation_distribution": [{"status": key, "count": value} for key, value in sorted(validation.items())],
        "capture_categories": capture_health(session_id)["categories"],
    }


def slow_flows(session_id: int, threshold_ms: int) -> list[FlowRecord]:
    return sorted(
        (flow for flow in _session_flows(session_id) if flow.duration_ms is not None and flow.duration_ms > threshold_ms),
        key=lambda flow: flow.duration_ms or 0,
        reverse=True,
    )


def _shape_keys(flow: FlowRecord) -> set[str] | None:
    if not flow.response_body:
        return None
    try:
        document = json.loads(flow.response_body)
    except json.JSONDecodeError:
        return None
    return set(document) if isinstance(document, dict) else {f"[{type(document).__name__}]"}


def compare_sessions(first_id: int, second_id: int, strategy: str = "smart") -> dict[str, Any]:
    first = {entry["endpoint"]: entry for entry in catalog(first_id, strategy)}
    second = {entry["endpoint"]: entry for entry in catalog(second_id, strategy)}
    first_flows = {flow.id: flow for flow in _session_flows(first_id)}
    second_flows = {flow.id: flow for flow in _session_flows(second_id)}

    def latest_keys(entry: dict[str, Any], flows: dict[int, FlowRecord]) -> set[str] | None:
        for flow_id in reversed(entry["flow_ids"]):
            keys = _shape_keys(flows[flow_id]) if flow_id in flows else None
            if keys is not None:
                return keys
        return None

    changed = []
    for key in sorted(first.keys() & second.keys()):
        a, b = first[key], second[key]
        keys_a, keys_b = latest_keys(a, first_flows), latest_keys(b, second_flows)
        status_a, status_b = dict(a["status_codes"]), dict(b["status_codes"])
        change = {
            "endpoint": key,
            "calls": [a["calls"], b["calls"]],
            "median_ms": [a["median_ms"], b["median_ms"]],
            "failed": [a["failed"], b["failed"]],
            "status_codes": [status_a, status_b],
            "status_changed": set(status_a) != set(status_b),
            "fields_added": sorted(keys_b - keys_a) if keys_a is not None and keys_b is not None else [],
            "fields_removed": sorted(keys_a - keys_b) if keys_a is not None and keys_b is not None else [],
        }
        change["changed"] = bool(change["status_changed"] or change["fields_added"] or change["fields_removed"])
        changed.append(change)
    return {
        "only_in_first": sorted(first.keys() - second.keys()),
        "only_in_second": sorted(second.keys() - first.keys()),
        "common": changed,
    }


def parse_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None
