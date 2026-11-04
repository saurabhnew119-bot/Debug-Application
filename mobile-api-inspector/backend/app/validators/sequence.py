"""Session-level checks that need several flows: repeated failures, duplicate submissions,
redundant repeated requests and response-shape changes.

Each insight cites the flow ids it is based on. Thresholds are deliberately conservative so a
finding is only raised when the captured evidence supports it.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import datetime
from typing import Any

from app.services.endpoints import endpoint_key

DUPLICATE_WINDOW_SECONDS = 2.0
REPEAT_WINDOW_SECONDS = 10.0
REPEAT_MIN_COUNT = 3
SHAPE_DEPTH = 3


def _time(flow: dict[str, Any]) -> float:
    try:
        return datetime.fromisoformat(flow["timestamp"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return 0.0


def _shape(value: Any, prefix: str = "", depth: int = 0) -> set[str]:
    """Key paths (to SHAPE_DEPTH) with value types; arrays contribute the shape of their items."""
    paths: set[str] = set()
    if depth >= SHAPE_DEPTH:
        return paths
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}"
            paths.add(f"{path}:{type(item).__name__}" if item is not None else f"{path}:null")
            paths |= _shape(item, path, depth + 1)
    elif isinstance(value, list):
        for item in value[:20]:
            paths |= _shape(item, f"{prefix}[]", depth + 1)
    return paths


def _empty_arrays(value: Any, prefix: str = "", depth: int = 0) -> set[str]:
    """Prefixes of empty arrays: their item fields are unknown, so absence there is not a shape change."""
    found: set[str] = set()
    if depth >= SHAPE_DEPTH:
        return found
    if isinstance(value, dict):
        for key, item in value.items():
            found |= _empty_arrays(item, f"{prefix}.{key}", depth + 1)
    elif isinstance(value, list):
        if not value:
            found.add(prefix)
        for item in value[:20]:
            found |= _empty_arrays(item, f"{prefix}[]", depth + 1)
    return found


def analyze(flows: list[dict[str, Any]], strategy: str = "smart") -> list[dict[str, Any]]:
    insights: list[dict[str, Any]] = []
    http_flows = [flow for flow in flows if flow.get("method")]
    by_endpoint: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for flow in sorted(http_flows, key=_time):
        by_endpoint[endpoint_key(flow.get("method"), flow.get("host"), flow.get("path"), strategy)].append(flow)

    for endpoint, items in by_endpoint.items():
        failures = [
            flow for flow in items
            if (flow.get("status_code") or 0) >= 500 or (flow.get("status_code") is None and flow.get("error"))
        ]
        if len(failures) >= 2:
            insights.append({
                "type": "repeated_failure",
                "severity": "high",
                "endpoint": endpoint,
                "title": f"Repeated server/network failures ({len(failures)} of {len(items)} calls)",
                "expected": "Endpoint responds without 5xx or network errors",
                "actual": ", ".join(sorted({str(flow.get("status_code") or "network error") for flow in failures})),
                "flow_ids": [flow["id"] for flow in failures],
            })

        method = endpoint.split(" ", 1)[0]
        if method in {"POST", "PUT", "PATCH", "DELETE"}:
            for previous, current in zip(items, items[1:]):
                gap = _time(current) - _time(previous)
                same_body = _digest(previous.get("request_body")) == _digest(current.get("request_body"))
                if 0 <= gap <= DUPLICATE_WINDOW_SECONDS and same_body and previous.get("request_body") is not None:
                    insights.append({
                        "type": "duplicate_submission",
                        "severity": "high",
                        "endpoint": endpoint,
                        "title": f"Possible duplicate submission ({gap * 1000:.0f} ms apart, identical body)",
                        "expected": "One submission per user action",
                        "actual": f"Two {method} requests with identical bodies {gap:.2f}s apart",
                        "flow_ids": [previous["id"], current["id"]],
                    })
        elif method == "GET":
            by_url: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for flow in items:
                by_url[flow.get("url") or ""].append(flow)
            for url, same in by_url.items():
                burst = _largest_burst(same)
                if len(burst) >= REPEAT_MIN_COUNT:
                    insights.append({
                        "type": "repeated_request",
                        "severity": "low",
                        "endpoint": endpoint,
                        "title": f"Same GET repeated {len(burst)}x within {REPEAT_WINDOW_SECONDS:.0f}s",
                        "expected": "No redundant identical fetches",
                        "actual": url,
                        "flow_ids": [flow["id"] for flow in burst],
                    })

        shapes: list[tuple[dict[str, Any], set[str], set[str]]] = []
        for flow in items:
            status = flow.get("status_code") or 0
            if not 200 <= status <= 299 or not flow.get("response_body"):
                continue
            try:
                document = json.loads(flow["response_body"])
                shapes.append((flow, _shape(document), _empty_arrays(document)))
            except json.JSONDecodeError:
                continue
        if len(shapes) >= 2:
            baseline_flow, baseline, baseline_empty = shapes[0]
            for flow, shape, empty in shapes[1:]:
                unknown = baseline_empty | empty
                differences = {
                    path for path in shape ^ baseline
                    if not any(path.startswith(f"{prefix}[]") for prefix in unknown)
                }
                if differences:
                    added, removed = sorted(differences & shape), sorted(differences & baseline)
                    insights.append({
                        "type": "shape_change",
                        "severity": "medium",
                        "endpoint": endpoint,
                        "title": "Response shape changed between calls",
                        "expected": "Consistent response structure for the endpoint",
                        "actual": f"added {added[:8]}; removed {removed[:8]}",
                        "flow_ids": [baseline_flow["id"], flow["id"]],
                    })
                    break
    return insights


def _digest(body: str | None) -> str | None:
    return hashlib.sha256(body.encode("utf-8")).hexdigest() if body is not None else None


def _largest_burst(flows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best: list[dict[str, Any]] = []
    start = 0
    for end in range(len(flows)):
        while _time(flows[end]) - _time(flows[start]) > REPEAT_WINDOW_SECONDS:
            start += 1
        if end - start + 1 > len(best):
            best = flows[start:end + 1]
    return best
