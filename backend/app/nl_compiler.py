"""Deterministic, offline policy-to-form/workflow compiler."""

from __future__ import annotations

import re
import uuid
from typing import Any

from .expression_engine import SafeExpressionError, compile_form, evaluate_and_validate_form, validate_expression
from .workflow_verifier import verify_workflow


def compile_policy(text: str, *, workspace_id: str = "ws_nebula", llm=None) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip() or len(text) > 20_000:
        raise ValueError("Policy text must contain 1–20000 characters")
    if llm:
        try:
            import json

            candidate = llm(text)
            candidate = json.loads(candidate) if isinstance(candidate, str) else candidate
            if not isinstance(candidate, dict):
                raise ValueError("LLM response must be an object")
            return _validate(candidate, workspace_id)
        except Exception:
            # An unreliable optional model never blocks deterministic offline generation.
            pass
    amount_match = re.search(r"(?:超过|高于|大于)\s*(\d+(?:\.\d+)?)\s*(万|千)?", text)
    amount = float(amount_match.group(1)) * {"万": 10000, "千": 1000, None: 1}[amount_match.group(2)] if amount_match else 50000
    ratio_match = re.search(r"(\d+)\s*/\s*(\d+)", text)
    ratio = int(ratio_match.group(1)) / int(ratio_match.group(2)) if ratio_match and int(ratio_match.group(2)) else 2 / 3
    if not 0 < ratio <= 1:
        raise ValueError("Countersign ratio must be in (0, 1]")
    finance, legal = bool(re.search(r"财务", text)), bool(re.search(r"法务", text))
    assignees = (["mem_finance"] if finance else []) + (["mem_legal"] if legal else [])
    if not assignees:
        assignees = ["mem_finance", "mem_legal"]
    fields = [{
        "key": "amount", "label": "采购金额", "type": "currency", "required": True,
        "min": 0, "max": amount,
    }]
    if re.search(r"独家|唯一来源", text):
        fields.append({"key": "exclusiveSource", "label": "是否独家来源", "type": "select",
                       "required": True, "options": [{"label": "是", "value": "yes"}, {"label": "否", "value": "no"}]})
        fields.append({"key": "sourceReason", "label": "独家来源说明", "type": "text", "required": True,
                       "visibleWhen": "exclusiveSource == 'yes'"})
    discount_match = re.search(r"折扣(?:不得)?(?:高于|超过|大于|不超过)?\s*(\d+(?:\.\d+)?)\s*%", text)
    if discount_match:
        fields.append({"key": "discount", "label": "折扣", "type": "number", "required": True,
                       "min": 0, "max": float(discount_match.group(1))})
    nodes = [
        {"id": "start", "name": "申请人提交", "kind": "start", "nextNodeId": "amount_gate"},
        {"id": "amount_gate", "name": "金额判断", "kind": "condition_gateway",
         "branches": [{"id": "threshold", "label": "超预算门槛", "expression": f"amount > {amount}",
                       "targetNodeId": "countersign", "priority": 1}],
         "defaultNextNodeId": "end"},
        {"id": "countersign", "name": "财务与法务会签", "kind": "parallel_countersign",
         "assigneeIds": assignees, "countersignPolicy": "ratio", "passRatio": ratio, "nextNodeId": "end"},
        {"id": "end", "name": "归档", "kind": "end"},
    ]
    candidate = {
        "schema": {"id": "schema_policy_draft", "workspaceId": workspace_id, "code": "POLICY-DRAFT",
                   "title": "制度申请", "description": "由确定性规则编译，可继续编辑。",
                   "version": 1, "updatedAt": "1970-01-01T00:00:00Z", "fields": fields,
                   "crossFieldRules": []},
        "formulas": {},
        "workflow": {"id": "wf_policy_draft", "workspaceId": workspace_id, "formSchemaId": "schema_policy_draft",
                     "name": "制度会签", "description": "", "version": 1, "nodes": nodes},
        "boundaryCases": _boundary_cases(fields),
    }
    return _validate(candidate, workspace_id)


def _boundary_cases(fields):
    keys = {field["key"] for field in fields}
    base = {"amount": 50000}
    if "exclusiveSource" in keys:
        base.update(exclusiveSource="no", sourceReason="")
    if "discount" in keys:
        base["discount"] = 30
    cases = []
    for change in ({}, {"amount": 0}, {"amount": 50000}, {"amount": 50001},
                   {"amount": -1}, {"amount": "invalid"}, {"discount": 30},
                   {"discount": 31, "exclusiveSource": "yes", "sourceReason": ""}):
        values = {**base, **change}
        evaluated, errors = evaluate_and_validate_form({"fields": fields, "crossFieldRules": []}, values)
        cases.append({"values": values, "evaluated": evaluated, "errors": errors})
    return cases


def _validate(candidate, workspace_id):
    schema, workflow = candidate.get("schema"), candidate.get("workflow")
    if not isinstance(schema, dict) or not isinstance(workflow, dict):
        raise ValueError("Compiler output must contain a schema and workflow")
    schema = {**schema, "workspaceId": workspace_id}
    workflow = {**workflow, "workspaceId": workspace_id, "formSchemaId": schema["id"]}
    order, plans = compile_form(schema)
    errors = verify_workflow(workflow)
    if errors:
        raise ValueError("; ".join(errors))
    # Compile-time fixtures exercise valid and invalid boundaries, including hidden required fields.
    fixtures = candidate.get("boundaryCases", _boundary_cases(schema["fields"]))
    if len(fixtures) != 8:
        raise ValueError("Exactly eight boundary test submissions are required")
    for fixture in fixtures:
        values, errors = evaluate_and_validate_form(schema, fixture.get("values", {}))
        fixture["evaluated"], fixture["errors"] = values, errors
    return {**candidate, "schema": schema, "workflow": workflow,
            "formulaOrder": [field["key"] for field in order],
            "subtableOrder": {key: [field["key"] for field in cols] for key, cols in plans.items()},
            "boundaryCases": fixtures, "publishable": True}
