from __future__ import annotations

import json

import pytest

from app.validators import engine, jsonpath, sequence


def flow(**overrides):
    base = {
        "id": 1, "method": "GET", "url": "https://api.test/v1/users/42?x=1", "host": "api.test",
        "path": "/v1/users/42?x=1", "status_code": 200, "duration_ms": 120, "capture_category": "https_decrypted",
        "content_type": "application/json", "response_size_bytes": 40, "request_headers": {"Authorization": "[REDACTED]"},
        "query_params": [["x", "1"]], "request_content_type": None, "request_body": None,
        "response_body": json.dumps({"id": 42, "name": "Ann", "tags": ["a", "b"], "nested": {"score": 7, "state": "OK"}}),
        "timestamp": "2026-01-01T00:00:00+00:00", "error": None, "body_note": None,
    }
    base.update(overrides)
    return base


def rule(assertion_type, **overrides):
    return {"assertion_type": assertion_type, "url_pattern": "*", "method": None, "json_path": None,
            "expected": None, "threshold": None, "warn_only": False, **overrides}


def test_jsonpath_subset() -> None:
    doc = {"a": {"b": [{"id": 1}, {"id": 2}]}, "odd key": 3}
    assert jsonpath.find(doc, "$.a.b[0].id") == [1]
    assert jsonpath.find(doc, "a.b[*].id") == [1, 2]
    assert jsonpath.find(doc, "$['odd key']") == [3]
    assert jsonpath.find(doc, "$.missing") == []
    with pytest.raises(jsonpath.JsonPathError):
        jsonpath.parse("$.a[?(@.id)]")


@pytest.mark.parametrize("assertion,kwargs,passing", [
    ("status_equals", {"expected": 200}, True),
    ("status_equals", {"expected": [201, 204]}, False),
    ("status_range", {"expected": {"min": 200, "max": 299}}, True),
    ("max_duration_ms", {"threshold": 100}, False),
    ("max_duration_ms", {"threshold": 500}, True),
    ("content_type", {"expected": "json"}, True),
    ("valid_json", {}, True),
    ("json_path_exists", {"json_path": "$.nested.score"}, True),
    ("json_path_exists", {"json_path": "$.nested.missing"}, False),
    ("json_path_type", {"json_path": "$.id", "expected": "integer"}, True),
    ("json_path_type", {"json_path": "$.id", "expected": "string"}, False),
    ("json_path_equals", {"json_path": "$.name", "expected": "Ann"}, True),
    ("json_path_in", {"json_path": "$.nested.state", "expected": ["OK", "PENDING"]}, True),
    ("json_path_regex", {"json_path": "$.name", "expected": "^[A-Z][a-z]+$"}, True),
    ("json_path_number_range", {"json_path": "$.nested.score", "expected": {"min": 10}}, False),
    ("json_path_array_length", {"json_path": "$.tags", "expected": {"min": 1, "max": 5}}, True),
    ("json_path_string_length", {"json_path": "$.name", "expected": {"max": 2}}, False),
    ("json_path_has_keys", {"json_path": "$", "expected": ["id", "name"]}, True),
    ("json_path_no_extra_keys", {"json_path": "$.nested", "expected": ["score"]}, False),
    ("json_schema", {"expected": {"type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}}, True),
    ("json_schema", {"expected": {"type": "object", "required": ["email"]}}, False),
    ("request_header_present", {"expected": "authorization"}, True),
    ("request_query_param_present", {"expected": "page"}, False),
    ("request_method_in", {"expected": ["GET"]}, True),
])
def test_assertions_pass_and_fail(assertion, kwargs, passing) -> None:
    outcome = engine.evaluate(rule(assertion, **kwargs), flow())
    assert outcome.status == (engine.PASS if passing else engine.FAIL), outcome


def test_non_200_is_not_a_failure_when_expected() -> None:
    created = flow(status_code=201)
    assert engine.evaluate(rule("status_equals", expected=[201]), created).status == engine.PASS
    assert engine.evaluate(rule("no_error_status", expected=[409]), flow(status_code=409)).status == engine.PASS
    assert engine.evaluate(rule("no_error_status"), flow(status_code=204)).status == engine.PASS


def test_missing_data_is_not_evaluated_rather_than_failed() -> None:
    no_body = flow(response_body=None, body_note="Body exceeds limit")
    assert engine.evaluate(rule("json_path_exists", json_path="$.id"), no_body).status == engine.NOT_EVALUATED
    tls = flow(capture_category="tls_client_rejected", status_code=None, method=None)
    assert engine.evaluate(rule("status_equals", expected=200), tls).status == engine.NOT_EVALUATED
    assert engine.evaluate(rule("max_duration_ms", threshold=5), flow(duration_ms=None)).status == engine.NOT_EVALUATED


def test_malformed_and_empty_bodies() -> None:
    assert engine.evaluate(rule("valid_json"), flow(response_body="{bad")).status == engine.FAIL
    assert engine.evaluate(rule("body_present"), flow(response_body="", response_size_bytes=0)).status == engine.FAIL


def test_warn_only_rules_produce_warning() -> None:
    outcome = engine.evaluate(rule("max_duration_ms", threshold=10, warn_only=True), flow())
    assert outcome.status == engine.WARNING


def test_redacted_values_are_not_compared() -> None:
    redacted = flow(response_body=json.dumps({"email": "[REDACTED]"}))
    assert engine.evaluate(rule("json_path_regex", json_path="$.email", expected="@"), redacted).status == engine.NOT_EVALUATED


def test_url_matching_modes() -> None:
    item = flow()
    assert engine.url_matches("*", item)
    assert engine.url_matches("/v1/users/*", item)
    assert engine.url_matches("api.test/v1/*", item)
    assert engine.url_matches(r"re:/users/\d+", item)
    assert not engine.url_matches("/v2/*", item)
    assert not engine.rule_applies({"method": "POST", "url_pattern": "*"}, item)


def test_sequence_analysis_detects_duplicates_failures_and_shape_changes() -> None:
    flows = [
        flow(id=1, method="POST", path="/cart", url="https://api.test/cart", request_body='{"a":1}', status_code=201,
             timestamp="2026-01-01T00:00:00+00:00"),
        flow(id=2, method="POST", path="/cart", url="https://api.test/cart", request_body='{"a":1}', status_code=201,
             timestamp="2026-01-01T00:00:00.500000+00:00"),
        flow(id=3, path="/rec", url="https://api.test/rec", status_code=500, timestamp="2026-01-01T00:00:01+00:00"),
        flow(id=4, path="/rec", url="https://api.test/rec", status_code=503, timestamp="2026-01-01T00:00:02+00:00"),
        flow(id=5, path="/me", url="https://api.test/me", response_body='{"id":1}', timestamp="2026-01-01T00:00:03+00:00"),
        flow(id=6, path="/me", url="https://api.test/me", response_body='{"id":1,"beta":true}', timestamp="2026-01-01T00:00:30+00:00"),
    ]
    types = {item["type"] for item in sequence.analyze(flows)}
    assert {"duplicate_submission", "repeated_failure", "shape_change"} <= types


def test_shape_change_ignores_fields_under_empty_arrays() -> None:
    flows = [
        flow(id=1, path="/o/1", url="https://api.test/o/1", response_body='{"id":1,"items":[{"sku":"A"}]}', timestamp="2026-01-01T00:00:00+00:00"),
        flow(id=2, path="/o/2", url="https://api.test/o/2", response_body='{"id":2,"items":[]}', timestamp="2026-01-01T00:00:20+00:00"),
    ]
    assert not [item for item in sequence.analyze(flows) if item["type"] == "shape_change"]
