from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.config import PROXY_PORT
from app.validators import engine, jsonpath

Platform = Literal["android", "ios", "both"]


class SessionPayload(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    app_name: str | None = Field(default=None, max_length=255)
    platform: Platform = "android"
    environment: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    scenario: str | None = Field(default=None, max_length=10000)
    app_version: str | None = Field(default=None, max_length=64)
    os_version: str | None = Field(default=None, max_length=64)
    device_model: str | None = Field(default=None, max_length=128)


class SessionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    app_name: str | None = Field(default=None, max_length=255)
    platform: Platform | None = None
    environment: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    scenario: str | None = Field(default=None, max_length=10000)
    app_version: str | None = Field(default=None, max_length=64)
    os_version: str | None = Field(default=None, max_length=64)
    device_model: str | None = Field(default=None, max_length=128)


class ProxyStartPayload(BaseModel):
    session_id: int = Field(gt=0)
    host: str
    port: int = Field(default=PROXY_PORT, ge=1024, le=65535)


class RulePayload(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    rule_set: str = Field(default="default", min_length=1, max_length=128)
    url_pattern: str = Field(default="*", min_length=1, max_length=2000)
    method: str | None = Field(default=None, max_length=16)
    assertion_type: str
    json_path: str | None = Field(default=None, max_length=1000)
    expected: Any = None
    threshold: float | None = Field(default=None, ge=0)
    severity: Literal["critical", "high", "medium", "low", "info"] = "medium"
    warn_only: bool = False
    tags: list[str] = Field(default_factory=list, max_length=50)
    enabled: bool = True

    @field_validator("method")
    @classmethod
    def _method(cls, value: str | None) -> str | None:
        if value in (None, "", "*", "ANY", "any"):
            return None
        if not re.fullmatch(r"[A-Za-z]{1,16}", value):
            raise ValueError("Method must be an HTTP method name or empty for any.")
        return value.upper()

    @model_validator(mode="after")
    def _consistent(self) -> "RulePayload":
        if self.assertion_type not in engine.ASSERTIONS:
            raise ValueError(f"Unknown assertion_type. Use one of: {', '.join(engine.ASSERTIONS)}")
        _, _, needs_path, _, uses_threshold = engine.ASSERTIONS[self.assertion_type]
        if needs_path and not self.json_path:
            raise ValueError(f"{self.assertion_type} requires json_path.")
        if self.json_path:
            jsonpath.parse(self.json_path)
        if uses_threshold and self.threshold is None:
            raise ValueError(f"{self.assertion_type} requires threshold.")
        if self.url_pattern.startswith("re:"):
            try:
                re.compile(self.url_pattern[3:])
            except re.error as exc:
                raise ValueError(f"Invalid URL regex: {exc}") from exc
        if self.assertion_type == "json_schema":
            import jsonschema

            if not isinstance(self.expected, dict):
                raise ValueError("json_schema expects a JSON Schema object in expected.")
            jsonschema.Draft202012Validator.check_schema(self.expected)
        if self.assertion_type == "json_path_regex":
            re.compile(str(self.expected))
        return self


class RuleImport(BaseModel):
    rules: list[RulePayload] = Field(max_length=2000)
    rule_set: str | None = Field(default=None, max_length=128)
    replace_rule_set: bool = False


class ValidationRun(BaseModel):
    session_id: int = Field(gt=0)
    flow_ids: list[int] | None = Field(default=None, max_length=10000)
    action_id: int | None = Field(default=None, gt=0)
    endpoint: str | None = Field(default=None, max_length=2000)
    rule_ids: list[int] | None = Field(default=None, max_length=2000)
    rule_set: str | None = Field(default=None, max_length=128)
    include_sequence: bool = True


class ReportRequest(BaseModel):
    session_id: int = Field(gt=0)
    format: Literal["xlsx", "csv", "json", "html"]
    table: Literal["flows", "findings", "endpoints", "slow"] = "flows"
    flow_ids: list[int] | None = Field(default=None, max_length=10000)
    action_id: int | None = Field(default=None, gt=0)


class PurgeRequest(BaseModel):
    older_than_days: int = Field(ge=1, le=3650)
