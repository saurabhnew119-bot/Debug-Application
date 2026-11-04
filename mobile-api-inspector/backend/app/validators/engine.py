"""Evaluates one validation rule against one captured flow.

Outcomes are PASS, FAIL, WARNING (a failure of a rule marked warn_only) and NOT_EVALUATED
(the flow lacks the data needed, e.g. an undecrypted TLS connection or a body that was not stored).
A non-200 status is never a failure by itself; only the configured expectation decides.
"""
from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import jsonschema

from app.validators import jsonpath

PASS, FAIL, WARNING, NOT_EVALUATED = "PASS", "FAIL", "WARNING", "NOT_EVALUATED"
STATUS_PRIORITY = {FAIL: 3, WARNING: 2, PASS: 1, NOT_EVALUATED: 0}
SEVERITIES = ("critical", "high", "medium", "low", "info")
REDACTED = "[REDACTED]"

# name -> (label, target, needs_json_path, expected-value hint, uses_threshold)
ASSERTIONS: dict[str, tuple[str, str, bool, str | None, bool]] = {
    "status_equals": ("Status code equals", "http", False, "200 or [200, 201]", False),
    "status_range": ("Status code in range", "http", False, '{"min": 200, "max": 299}', False),
    "no_error_status": ("No 4xx/5xx (except allowed)", "http", False, "[409] allowed business errors (optional)", False),
    "no_redirect": ("No redirect (3xx)", "http", False, None, False),
    "content_type": ("Response Content-Type contains", "http", False, '"application/json"', False),
    "max_duration_ms": ("Response time at most (ms)", "performance", False, None, True),
    "body_present": ("Response body is not empty", "http", False, None, False),
    "valid_json": ("Response body is valid JSON", "json", False, None, False),
    "json_path_exists": ("JSON path exists", "json", True, None, False),
    "json_path_not_null": ("JSON path exists and is not null", "json", True, None, False),
    "json_path_type": ("JSON path type", "json", True, '"string" | "number" | "integer" | "boolean" | "array" | "object" | "null"', False),
    "json_path_equals": ("JSON path equals", "json", True, "any JSON value", False),
    "json_path_in": ("JSON path in allowed values", "json", True, '["ACTIVE", "PENDING"]', False),
    "json_path_regex": ("JSON path matches regex", "json", True, '"^[A-Z]{3}$"', False),
    "json_path_string_length": ("String length range", "json", True, '{"min": 1, "max": 64}', False),
    "json_path_number_range": ("Number range", "json", True, '{"min": 0, "max": 100}', False),
    "json_path_array_length": ("Array length range", "json", True, '{"min": 1}', False),
    "json_path_has_keys": ("Object has required properties", "json", True, '["id", "name"]', False),
    "json_path_no_extra_keys": ("Object has no unexpected properties", "json", True, '["id", "name"]', False),
    "json_schema": ("Matches JSON Schema", "json", False, '{"type": "object", "required": ["id"]}', False),
    "request_header_present": ("Request header present", "request", False, '"Authorization"', False),
    "request_query_param_present": ("Request query parameter present", "request", False, '"page"', False),
    "request_body_field_present": ("Request JSON body field present", "request", True, None, False),
    "request_content_type": ("Request Content-Type contains", "request", False, '"application/json"', False),
    "request_method_in": ("Request method allowed for endpoint", "request", False, '["GET", "POST"]', False),
}

SUGGESTIONS = {
    "http": [
        "Compare the failing request with a passing one for the same endpoint (headers, query, body).",
        "Check backend logs for the request time shown in the evidence.",
        "Confirm the expected status is documented for this scenario (some 4xx are valid business responses).",
    ],
    "performance": [
        "Re-run the scenario on the same network to rule out Wi-Fi latency.",
        "Check whether the slow call is the first one after app launch (cold start, DNS, TLS setup).",
        "Compare against the endpoint's median in the API Catalog.",
    ],
    "json": [
        "Inspect the Response Body tab for the actual structure.",
        "Check whether the API version or feature flag differs from the documented contract.",
        "Verify the field is not conditionally omitted for this user/state.",
    ],
    "request": [
        "Check the app screen/action that produced this request.",
        "Compare with a request from a known-good build.",
    ],
}


@dataclass
class Outcome:
    status: str
    message: str
    expected: str
    actual: str


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value


def url_matches(pattern: str | None, flow: dict[str, Any]) -> bool:
    pattern = (pattern or "*").strip() or "*"
    url = flow.get("url") or ""
    if pattern.startswith("re:"):
        try:
            return re.search(pattern[3:], url) is not None
        except re.error:
            return False
    if pattern.startswith("/"):
        return fnmatch.fnmatchcase(urlsplit(url).path or "/", pattern)
    host_path = f"{flow.get('host') or ''}{urlsplit(url).path}"
    return fnmatch.fnmatchcase(url, pattern) or fnmatch.fnmatchcase(host_path, pattern)


def rule_applies(rule: dict[str, Any], flow: dict[str, Any]) -> bool:
    method = (rule.get("method") or "*").upper()
    if method not in {"*", "ANY"} and (flow.get("method") or "").upper() != method:
        return False
    return url_matches(rule.get("url_pattern"), flow)


def _range(expected: Any) -> tuple[float | None, float | None]:
    if isinstance(expected, dict):
        return expected.get("min"), expected.get("max")
    if isinstance(expected, list) and len(expected) == 2:
        return expected[0], expected[1]
    raise ValueError('Expected value must be {"min": ..., "max": ...}.')


def _in_range(value: float, bounds: tuple[float | None, float | None]) -> bool:
    low, high = bounds
    return (low is None or value >= low) and (high is None or value <= high)


def _json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object"


def evaluate(rule: dict[str, Any], flow: dict[str, Any]) -> Outcome:
    kind = rule["assertion_type"]
    expected = rule.get("expected")
    try:
        outcome = _evaluate(kind, rule, flow, expected)
    except (ValueError, TypeError, re.error, jsonpath.JsonPathError, jsonschema.SchemaError) as exc:
        outcome = Outcome(NOT_EVALUATED, f"Rule configuration error: {exc}", _dump(expected), "n/a")
    if outcome.status == FAIL and rule.get("warn_only"):
        outcome.status = WARNING
    return outcome


def _evaluate(kind: str, rule: dict[str, Any], flow: dict[str, Any], expected: Any) -> Outcome:
    category = flow.get("capture_category")
    status = flow.get("status_code")
    target = ASSERTIONS.get(kind, ("", "", False, None, False))[1]
    if kind not in ASSERTIONS:
        return Outcome(NOT_EVALUATED, f"Unknown assertion type '{kind}'.", _dump(expected), "n/a")

    if category in {"tls_client_rejected", "tls_passthrough", "tls_upstream_failed"}:
        return Outcome(NOT_EVALUATED, "TLS was not decrypted; only connection metadata exists.", _dump(expected), "no HTTP data")

    if target == "request":
        return _evaluate_request(kind, rule, flow, expected)

    if status is None:
        reason = flow.get("error") or "no response captured"
        if kind in {"status_equals", "status_range", "no_error_status", "body_present"}:
            return Outcome(FAIL, f"No HTTP response: {reason}", _dump(expected), "no response")
        return Outcome(NOT_EVALUATED, f"No HTTP response: {reason}", _dump(expected), "no response")

    if kind == "status_equals":
        allowed = expected if isinstance(expected, list) else [expected]
        allowed = [int(item) for item in allowed]
        ok = status in allowed
        return Outcome(PASS if ok else FAIL, f"Status {status}", f"status in {allowed}", str(status))
    if kind == "status_range":
        bounds = (200, 299) if expected in (None, "2xx") else _range(expected)
        ok = _in_range(status, bounds)
        return Outcome(PASS if ok else FAIL, f"Status {status}", f"status {bounds[0]}..{bounds[1]}", str(status))
    if kind == "no_error_status":
        allowed = [int(item) for item in (expected or [])]
        ok = status < 400 or status in allowed
        return Outcome(PASS if ok else FAIL, f"Status {status}", f"< 400 or one of {allowed}", str(status))
    if kind == "no_redirect":
        ok = not 300 <= status <= 399
        location = (flow.get("response_headers") or {}).get("location") or (flow.get("response_headers") or {}).get("Location")
        return Outcome(PASS if ok else FAIL, f"Status {status}", "not 3xx", f"{status}{f' -> {location}' if location else ''}")
    if kind == "content_type":
        actual = flow.get("content_type") or ""
        ok = str(expected).lower() in actual.lower()
        return Outcome(PASS if ok else FAIL, f"Content-Type '{actual or 'missing'}'", f"contains '{expected}'", actual or "missing")
    if kind == "max_duration_ms":
        threshold = rule.get("threshold")
        if threshold is None:
            raise ValueError("Set a threshold (ms).")
        duration = flow.get("duration_ms")
        if duration is None:
            return Outcome(NOT_EVALUATED, "Timing unavailable.", f"<= {threshold} ms", "unknown")
        ok = duration <= threshold
        return Outcome(PASS if ok else FAIL, f"{duration} ms", f"<= {threshold:g} ms", f"{duration} ms")
    if kind == "body_present":
        size = flow.get("response_size_bytes")
        if size is None:
            return Outcome(NOT_EVALUATED, "Response size unknown.", "non-empty body", "unknown")
        ok = size > 0
        return Outcome(PASS if ok else FAIL, f"Body {size} bytes", "non-empty body", f"{size} bytes")

    # JSON response assertions need the stored body.
    body = flow.get("response_body")
    if body is None:
        note = flow.get("body_note") or "Response body was not stored."
        return Outcome(NOT_EVALUATED, note, _dump(expected), "body not available")
    try:
        document = json.loads(body)
    except json.JSONDecodeError as exc:
        if kind == "valid_json":
            return Outcome(FAIL, f"Invalid JSON: {exc.msg} at position {exc.pos}", "valid JSON", body[:200] or "(empty body)")
        return Outcome(FAIL, "Response body is not valid JSON.", _dump(expected), body[:200] or "(empty body)")
    if kind == "valid_json":
        return Outcome(PASS, "Valid JSON", "valid JSON", "valid JSON")
    if kind == "json_schema":
        root = jsonpath.find(document, rule["json_path"]) if rule.get("json_path") else [document]
        if not root:
            return Outcome(FAIL, f"Path {rule['json_path']} not found.", "schema match", "path missing")
        validator = jsonschema.Draft202012Validator(expected or {})
        validator.check_schema(expected or {})
        errors = sorted(validator.iter_errors(root[0]), key=lambda error: list(error.path))
        if not errors:
            return Outcome(PASS, "Matches schema", "schema match", "schema match")
        details = "; ".join(f"{'/'.join(map(str, error.path)) or '(root)'}: {error.message}" for error in errors[:5])
        return Outcome(FAIL, f"{len(errors)} schema violation(s)", "schema match", details)
    return _evaluate_path(kind, rule, document, expected)


def _evaluate_path(kind: str, rule: dict[str, Any], document: Any, expected: Any) -> Outcome:
    path = rule.get("json_path")
    if not path:
        raise ValueError("This assertion needs a JSON path.")
    values = jsonpath.find(document, path)
    want = _describe(kind, expected)
    if not values:
        return Outcome(FAIL, f"{path} not found in response.", want, "path missing")
    if kind == "json_path_exists":
        return Outcome(PASS, f"{path} exists", want, f"{len(values)} match(es)")
    if any(value == REDACTED for value in values) and kind not in {"json_path_not_null"}:
        return Outcome(NOT_EVALUATED, f"{path} was redacted at capture time.", want, REDACTED)
    failures = [value for value in values if not _check_value(kind, value, expected)]
    actual = json.dumps(failures[0] if failures else values[0], ensure_ascii=False)
    if len(actual) > 300:
        actual = actual[:300] + "…"
    if failures:
        suffix = f" ({len(failures)} of {len(values)} values)" if len(values) > 1 else ""
        return Outcome(FAIL, f"{path} did not satisfy {kind}{suffix}", want, actual)
    return Outcome(PASS, f"{path} satisfied {kind}", want, actual)


def _describe(kind: str, expected: Any) -> str:
    return {
        "json_path_exists": "path exists",
        "json_path_not_null": "not null",
        "json_path_type": f"type {expected}",
        "json_path_equals": f"equals {_dump(expected)}",
        "json_path_in": f"one of {_dump(expected)}",
        "json_path_regex": f"matches /{expected}/",
        "json_path_string_length": f"string length {_dump(expected)}",
        "json_path_number_range": f"number in {_dump(expected)}",
        "json_path_array_length": f"array length {_dump(expected)}",
        "json_path_has_keys": f"has keys {_dump(expected)}",
        "json_path_no_extra_keys": f"only keys {_dump(expected)}",
    }.get(kind, _dump(expected))


def _check_value(kind: str, value: Any, expected: Any) -> bool:
    if kind == "json_path_not_null":
        return value is not None
    if kind == "json_path_type":
        actual = _json_type(value)
        return actual == expected or (expected == "number" and actual in {"integer", "number"})
    if kind == "json_path_equals":
        return value == expected
    if kind == "json_path_in":
        if not isinstance(expected, list):
            raise ValueError("Expected value must be a JSON array of allowed values.")
        return value in expected
    if kind == "json_path_regex":
        return isinstance(value, str) and re.search(str(expected), value) is not None
    if kind == "json_path_string_length":
        return isinstance(value, str) and _in_range(len(value), _range(expected))
    if kind == "json_path_number_range":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and _in_range(value, _range(expected))
    if kind == "json_path_array_length":
        return isinstance(value, list) and _in_range(len(value), _range(expected))
    if kind == "json_path_has_keys":
        return isinstance(value, dict) and all(key in value for key in expected or [])
    if kind == "json_path_no_extra_keys":
        return isinstance(value, dict) and set(value) <= set(expected or [])
    raise ValueError(f"Unsupported assertion {kind}")


def _evaluate_request(kind: str, rule: dict[str, Any], flow: dict[str, Any], expected: Any) -> Outcome:
    if kind == "request_header_present":
        name = str(expected or "").lower()
        headers = {key.lower() for key in (flow.get("request_headers") or {})}
        ok = name in headers
        # Values are never echoed: auth headers are secrets even after redaction.
        return Outcome(PASS if ok else FAIL, f"Header '{expected}' {'present' if ok else 'missing'}",
                       f"header '{expected}' present", "present (value hidden)" if ok else "missing")
    if kind == "request_query_param_present":
        names = {pair[0] for pair in flow.get("query_params") or []}
        ok = str(expected) in names
        return Outcome(PASS if ok else FAIL, f"Query '{expected}' {'present' if ok else 'missing'}",
                       f"query parameter '{expected}'", "present" if ok else f"missing (have: {sorted(names)})")
    if kind == "request_content_type":
        actual = flow.get("request_content_type") or ""
        ok = str(expected).lower() in actual.lower()
        return Outcome(PASS if ok else FAIL, f"Request Content-Type '{actual or 'missing'}'", f"contains '{expected}'", actual or "missing")
    if kind == "request_method_in":
        allowed = [str(item).upper() for item in (expected if isinstance(expected, list) else [expected])]
        method = (flow.get("method") or "").upper()
        ok = method in allowed
        return Outcome(PASS if ok else FAIL, f"Method {method}", f"one of {allowed}", method)
    if kind == "request_body_field_present":
        body = flow.get("request_body")
        if body is None:
            return Outcome(NOT_EVALUATED, flow.get("body_note") or "Request body not stored.", "field present", "body not available")
        try:
            document = json.loads(body)
        except json.JSONDecodeError:
            return Outcome(FAIL, "Request body is not JSON.", "JSON body with field", body[:200] or "(empty body)")
        found = jsonpath.find(document, rule.get("json_path") or "")
        return Outcome(PASS if found else FAIL, f"{rule.get('json_path')} {'present' if found else 'missing'}",
                       f"{rule.get('json_path')} present", "present" if found else "missing")
    raise ValueError(f"Unsupported request assertion {kind}")


def suggestions_for(kind: str) -> list[str]:
    return SUGGESTIONS.get(ASSERTIONS.get(kind, ("", "http"))[1], SUGGESTIONS["http"])
