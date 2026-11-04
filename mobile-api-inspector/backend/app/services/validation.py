from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from typing import Any, Iterable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import FindingRecord, FlowRecord, FlowValidationRecord, RuleRecord
from app.services.endpoints import endpoint_key
from app.services.flow_store import FlowStore
from app.validators import engine, sequence


def serialize_rule(rule: RuleRecord) -> dict[str, Any]:
    return {
        "id": rule.id,
        "name": rule.name,
        "description": rule.description,
        "rule_set": rule.rule_set,
        "url_pattern": rule.url_pattern,
        "method": rule.method,
        "assertion_type": rule.assertion_type,
        "json_path": rule.json_path,
        "expected": rule.expected,
        "threshold": rule.threshold,
        "severity": rule.severity,
        "warn_only": rule.warn_only,
        "tags": rule.tags or [],
        "enabled": rule.enabled,
        "created_at": rule.created_at.isoformat() if rule.created_at else None,
        "updated_at": rule.updated_at.isoformat() if rule.updated_at else None,
    }


def serialize_finding(finding: FindingRecord) -> dict[str, Any]:
    return {
        "id": finding.id,
        "finding_id": finding.finding_id,
        "session_id": finding.session_id,
        "flow_id": finding.flow_pk,
        "rule_id": finding.rule_id,
        "rule_name": finding.rule_name,
        "kind": finding.kind,
        "status": finding.status,
        "severity": finding.severity,
        "endpoint": finding.endpoint,
        "expected": finding.expected,
        "actual": finding.actual,
        "evidence": finding.evidence,
        "reproducibility": finding.reproducibility,
        "suggestions": finding.suggestions or [],
        "timestamp": finding.flow_timestamp.isoformat() if finding.flow_timestamp else None,
        "created_at": finding.created_at.isoformat() if finding.created_at else None,
    }


def _evidence(flow: dict[str, Any]) -> dict[str, Any]:
    body = flow.get("response_body")
    return {
        "method": flow.get("method"),
        "url": flow.get("url"),
        "status_code": flow.get("status_code"),
        "duration_ms": flow.get("duration_ms"),
        "content_type": flow.get("content_type"),
        "capture_category": flow.get("capture_category"),
        "response_excerpt": body[:1000] if isinstance(body, str) else None,
        "body_note": flow.get("body_note"),
    }


def validate_flows(
    db: Session,
    flows: Iterable[FlowRecord],
    rules: list[RuleRecord],
    strategy: str = "smart",
) -> Counter[str]:
    """Runs rules against flows, replacing earlier results for the same (flow, rule) pairs."""
    counts: Counter[str] = Counter()
    rule_dicts = [(rule, serialize_rule(rule)) for rule in rules if rule.enabled]
    touched_sessions: set[int] = set()
    for record in flows:
        flow = FlowStore.serialize(record)
        rule_ids = [rule.id for rule, _ in rule_dicts]
        db.execute(delete(FlowValidationRecord).where(
            FlowValidationRecord.flow_pk == record.id, FlowValidationRecord.rule_id.in_(rule_ids)))
        db.execute(delete(FindingRecord).where(
            FindingRecord.flow_pk == record.id, FindingRecord.rule_id.in_(rule_ids)))
        for rule, rule_dict in rule_dicts:
            if not engine.rule_applies(rule_dict, flow):
                continue
            outcome = engine.evaluate(rule_dict, flow)
            counts[outcome.status] += 1
            db.add(FlowValidationRecord(
                flow_pk=record.id, session_id=record.session_id, rule_id=rule.id, rule_name=rule.name,
                status=outcome.status, message=outcome.message,
            ))
            if outcome.status in {engine.FAIL, engine.WARNING}:
                db.add(FindingRecord(
                    finding_id=f"F-{uuid.uuid4().hex[:10].upper()}",
                    session_id=record.session_id,
                    flow_pk=record.id,
                    rule_id=rule.id,
                    rule_name=rule.name,
                    kind="rule",
                    status=outcome.status,
                    severity=rule.severity,
                    endpoint=endpoint_key(record.method, record.host, record.path, strategy),
                    expected=outcome.expected,
                    actual=outcome.actual,
                    evidence={**_evidence(flow), "message": outcome.message},
                    suggestions=engine.suggestions_for(rule.assertion_type),
                    flow_timestamp=record.timestamp,
                ))
        if record.session_id is not None:
            touched_sessions.add(record.session_id)
        db.flush()
        _refresh_flow_status(db, record)
    for session_id in touched_sessions:
        _refresh_reproducibility(db, session_id, strategy)
    db.commit()
    return counts


def _refresh_flow_status(db: Session, record: FlowRecord) -> None:
    statuses = db.execute(
        select(FlowValidationRecord.status).where(FlowValidationRecord.flow_pk == record.id)
    ).scalars().all()
    record.validation_status = (
        max(statuses, key=lambda status: engine.STATUS_PRIORITY.get(status, 0)) if statuses else None
    )


def _refresh_reproducibility(db: Session, session_id: int, strategy: str) -> None:
    rows = db.execute(
        select(FlowValidationRecord.rule_id, FlowValidationRecord.status, FlowRecord.method, FlowRecord.host, FlowRecord.path)
        .join(FlowRecord, FlowRecord.id == FlowValidationRecord.flow_pk)
        .where(FlowValidationRecord.session_id == session_id)
    ).all()
    groups: dict[tuple[int, str], Counter[str]] = defaultdict(Counter)
    for rule_id, status, method, host, path in rows:
        groups[(rule_id, endpoint_key(method, host, path, strategy))][status] += 1
    findings = db.execute(
        select(FindingRecord).where(FindingRecord.session_id == session_id, FindingRecord.kind == "rule")
    ).scalars().all()
    for finding in findings:
        group = groups.get((finding.rule_id, finding.endpoint or ""), Counter())
        failing = group[engine.FAIL] + group[engine.WARNING]
        evaluated = failing + group[engine.PASS]
        if evaluated <= 1:
            finding.reproducibility = "Observed once in this session (not yet reproduced)"
        elif failing == evaluated:
            finding.reproducibility = f"Reproduced: failed in all {evaluated} matching requests"
        else:
            finding.reproducibility = f"Intermittent: failed in {failing} of {evaluated} matching requests"


def run_sequence_checks(db: Session, session_id: int, strategy: str = "smart") -> int:
    db.execute(delete(FindingRecord).where(FindingRecord.session_id == session_id, FindingRecord.kind == "sequence"))
    records = db.execute(select(FlowRecord).where(FlowRecord.session_id == session_id)).scalars().all()
    by_id = {record.id: record for record in records}
    insights = sequence.analyze([FlowStore.serialize(record) for record in records], strategy)
    for insight in insights:
        first = by_id.get(insight["flow_ids"][0])
        db.add(FindingRecord(
            finding_id=f"S-{uuid.uuid4().hex[:10].upper()}",
            session_id=session_id,
            flow_pk=insight["flow_ids"][0],
            rule_id=None,
            rule_name=f"Sequence: {insight['type'].replace('_', ' ')}",
            kind="sequence",
            status=engine.WARNING,
            severity=insight["severity"],
            endpoint=insight["endpoint"],
            expected=insight["expected"],
            actual=insight["actual"],
            evidence={"title": insight["title"], "related_flow_ids": insight["flow_ids"]},
            reproducibility=f"Based on {len(insight['flow_ids'])} captured requests",
            suggestions=[
                "Open each related flow and compare timing, request body and response.",
                "Repeat the user action once and check whether the pattern recurs.",
            ],
            flow_timestamp=first.timestamp if first else None,
        ))
    db.commit()
    return len(insights)


def validate_new_flow_ids(flow_ids: list[int], strategy: str) -> Counter[str]:
    """Used by live ingestion: applies enabled rules to freshly captured flows."""
    with SessionLocal() as db:
        rules = db.execute(select(RuleRecord).where(RuleRecord.enabled.is_(True))).scalars().all()
        if not rules or not flow_ids:
            return Counter()
        flows = db.execute(select(FlowRecord).where(FlowRecord.id.in_(flow_ids))).scalars().all()
        return validate_flows(db, flows, list(rules), strategy)


def flow_validations(flow_pk: int) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.execute(
            select(FlowValidationRecord).where(FlowValidationRecord.flow_pk == flow_pk).order_by(FlowValidationRecord.rule_name)
        ).scalars().all()
        return [
            {
                "rule_id": row.rule_id,
                "rule_name": row.rule_name,
                "status": row.status,
                "message": row.message,
                "evaluated_at": row.evaluated_at.isoformat() if row.evaluated_at else None,
            }
            for row in rows
        ]
