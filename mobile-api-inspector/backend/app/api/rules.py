from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import delete, func, select

from app.database import SessionLocal
from app.models import FindingRecord, FlowRecord, RuleRecord
from app.schemas import RuleImport, RulePayload, ValidationRun
from app.services.endpoints import endpoint_key
from app.services.settings import load_settings
from app.services.validation import run_sequence_checks, serialize_finding, serialize_rule, validate_flows
from app.validators import engine

router = APIRouter(prefix="/api/v1", tags=["validation"])


@router.get("/rules/assertions")
def assertion_types() -> list[dict[str, Any]]:
    return [
        {"type": key, "label": label, "target": target, "needs_json_path": needs_path,
         "expected_hint": hint, "uses_threshold": threshold}
        for key, (label, target, needs_path, hint, threshold) in engine.ASSERTIONS.items()
    ]


@router.get("/rules")
def list_rules(rule_set: str | None = Query(default=None, max_length=128)) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        query = select(RuleRecord).order_by(RuleRecord.rule_set, RuleRecord.name)
        if rule_set:
            query = query.where(RuleRecord.rule_set == rule_set)
        return [serialize_rule(rule) for rule in db.execute(query).scalars()]


@router.get("/rules/sets")
def rule_sets() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.execute(select(RuleRecord.rule_set, func.count(RuleRecord.id)).group_by(RuleRecord.rule_set)).all()
        return [{"rule_set": name, "count": count} for name, count in rows]


@router.post("/rules", status_code=201)
def create_rule(payload: RulePayload) -> dict[str, Any]:
    with SessionLocal() as db:
        rule = RuleRecord(**payload.model_dump())
        db.add(rule)
        db.commit()
        db.refresh(rule)
        return serialize_rule(rule)


@router.get("/rules/export")
def export_rules(rule_set: str | None = Query(default=None, max_length=128)) -> dict[str, Any]:
    rules = list_rules(rule_set)
    exported = [{key: value for key, value in rule.items() if key not in {"id", "created_at", "updated_at"}} for rule in rules]
    return {"format": "mobile-application-inspector/rules", "version": 1, "rules": exported}


@router.post("/rules/import")
def import_rules(payload: RuleImport) -> dict[str, Any]:
    with SessionLocal() as db:
        if payload.replace_rule_set and payload.rule_set:
            db.execute(delete(RuleRecord).where(RuleRecord.rule_set == payload.rule_set))
        for item in payload.rules:
            data = item.model_dump()
            if payload.rule_set:
                data["rule_set"] = payload.rule_set
            db.add(RuleRecord(**data))
        db.commit()
    return {"imported": len(payload.rules)}


def _get_rule(db, rule_id: int) -> RuleRecord:
    rule = db.get(RuleRecord, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    return rule


@router.get("/rules/{rule_id}")
def get_rule(rule_id: int) -> dict[str, Any]:
    with SessionLocal() as db:
        return serialize_rule(_get_rule(db, rule_id))


@router.put("/rules/{rule_id}")
def update_rule(rule_id: int, payload: RulePayload) -> dict[str, Any]:
    with SessionLocal() as db:
        rule = _get_rule(db, rule_id)
        for key, value in payload.model_dump().items():
            setattr(rule, key, value)
        db.commit()
        db.refresh(rule)
        return serialize_rule(rule)


@router.post("/rules/{rule_id}/duplicate", status_code=201)
def duplicate_rule(rule_id: int) -> dict[str, Any]:
    with SessionLocal() as db:
        source = serialize_rule(_get_rule(db, rule_id))
        data = {key: value for key, value in source.items() if key not in {"id", "created_at", "updated_at"}}
        data["name"] = f"{data['name']} (copy)"[:255]
        copy = RuleRecord(**data)
        db.add(copy)
        db.commit()
        db.refresh(copy)
        return serialize_rule(copy)


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int) -> dict[str, Any]:
    with SessionLocal() as db:
        db.delete(_get_rule(db, rule_id))
        db.execute(delete(FindingRecord).where(FindingRecord.rule_id == rule_id))
        db.commit()
    return {"deleted": True}


@router.post("/validations/run")
def run_validations(payload: ValidationRun) -> dict[str, Any]:
    settings = load_settings()
    with SessionLocal() as db:
        rule_query = select(RuleRecord).where(RuleRecord.enabled.is_(True))
        if payload.rule_ids:
            rule_query = rule_query.where(RuleRecord.id.in_(payload.rule_ids))
        if payload.rule_set:
            rule_query = rule_query.where(RuleRecord.rule_set == payload.rule_set)
        rules = list(db.execute(rule_query).scalars())
        flow_query = select(FlowRecord).where(FlowRecord.session_id == payload.session_id)
        if payload.flow_ids:
            flow_query = flow_query.where(FlowRecord.id.in_(payload.flow_ids))
        if payload.action_id:
            flow_query = flow_query.where(FlowRecord.action_id == payload.action_id)
        flows = list(db.execute(flow_query).scalars())
        if payload.endpoint:
            flows = [
                flow for flow in flows
                if endpoint_key(flow.method, flow.host, flow.path, settings.normalization) == payload.endpoint
            ]
        counts: Counter[str] = validate_flows(db, flows, rules, settings.normalization) if rules else Counter()
        sequence_findings = (
            run_sequence_checks(db, payload.session_id, settings.normalization)
            if payload.include_sequence and not payload.flow_ids and not payload.endpoint and not payload.action_id
            else None
        )
    return {
        "flows_considered": len(flows),
        "rules_applied": len(rules),
        "results": {status: counts.get(status, 0) for status in (engine.PASS, engine.FAIL, engine.WARNING, engine.NOT_EVALUATED)},
        "sequence_findings": sequence_findings,
        "note": None if rules else "No enabled rules matched the request; create rules on the Validation Rules page.",
    }


@router.get("/findings")
def list_findings(
    session_id: int = Query(gt=0),
    status: str | None = Query(default=None, pattern="^(FAIL|WARNING)$"),
    severity: str | None = Query(default=None, pattern="^(critical|high|medium|low|info)$"),
    kind: str | None = Query(default=None, pattern="^(rule|sequence)$"),
    flow_id: int | None = None,
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    with SessionLocal() as db:
        conditions = [FindingRecord.session_id == session_id]
        if status:
            conditions.append(FindingRecord.status == status)
        if severity:
            conditions.append(FindingRecord.severity == severity)
        if kind:
            conditions.append(FindingRecord.kind == kind)
        if flow_id:
            conditions.append(FindingRecord.flow_pk == flow_id)
        total = db.execute(select(func.count(FindingRecord.id)).where(*conditions)).scalar_one()
        rows = db.execute(
            select(FindingRecord).where(*conditions).order_by(FindingRecord.flow_timestamp.desc()).limit(limit).offset(offset)
        ).scalars()
        return {"items": [serialize_finding(row) for row in rows], "total": total}


@router.delete("/findings")
def clear_findings(session_id: int = Query(gt=0)) -> dict[str, Any]:
    with SessionLocal() as db:
        removed = db.execute(delete(FindingRecord).where(FindingRecord.session_id == session_id)).rowcount
        db.commit()
    return {"deleted": removed}
