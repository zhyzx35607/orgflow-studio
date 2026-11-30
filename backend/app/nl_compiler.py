"""Deterministic, offline policy-to-form/workflow compiler."""

from __future__ import annotations

import json
import logging
import math
import os
import re
from typing import Any

import httpx

from .expression_engine import compile_form, evaluate_and_validate_form
from .workflow_service import apply_ticket_transition, build_new_ticket

logger = logging.getLogger(__name__)
from .workflow_verifier import verify_workflow


def compile_policy(text: str, *, workspace_id: str = "ws_nebula", llm=None) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip() or len(text) > 20_000:
        raise ValueError("Policy text must contain 1–20000 characters")
    if llm:
        try:
            candidate = llm(text)
            candidate = json.loads(candidate) if isinstance(candidate, str) else candidate
            if not isinstance(candidate, dict):
                raise ValueError("LLM response must be an object")
            return _validate(candidate, workspace_id)
        except (ValueError, TypeError, KeyError, httpx.HTTPError) as exc:
            logger.warning("Optional LLM adapter failed; using the deterministic compiler: %s", exc)
    amount_match = re.search(r"(?:超过|高于|大于)\s*(\d+(?:\.\d+)?)\s*(万|千)?", text)
    amount = float(amount_match.group(1)) * {"万": 10000, "千": 1000, None: 1}[amount_match.group(2)] if amount_match else 50000
    if not math.isfinite(amount):
        raise ValueError("Amount threshold must be finite")
    ratio_match = re.search(r"(\d+)\s*/\s*(\d+)", text)
    ratio = int(ratio_match.group(1)) / int(ratio_match.group(2)) if ratio_match and int(ratio_match.group(2)) else (0 if ratio_match else 2 / 3)
    if not 0 < ratio <= 1:
        raise ValueError("Countersign ratio must be in (0, 1]")
    finance, legal = bool(re.search(r"财务", text)), bool(re.search(r"法务", text))
    assignees = (["mem_finance"] if finance else []) + (["mem_legal"] if legal else [])
    if not assignees:
        assignees = ["mem_finance", "mem_legal"]
    fields = [{
        "key": "amount", "label": "采购金额", "type": "currency", "required": True,
        "min": 0,
    }]
    if re.search(r"独家|唯一来源", text):
        fields.append({"key": "exclusiveSource", "label": "是否独家来源", "type": "select",
                       "required": True, "options": [{"label": "是", "value": "yes"}, {"label": "否", "value": "no"}]})
        fields.append({"key": "sourceReason", "label": "独家来源说明", "type": "attachment", "required": True,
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
    }
    return _validate(candidate, workspace_id, amount)


def openai_policy_adapter(text: str):
    """Use a configured OpenAI-compatible chat completions endpoint."""
    base_url = os.environ["ORGFLOW_LLM_BASE_URL"].rstrip("/")
    api_key = os.environ.get("ORGFLOW_LLM_API_KEY")
    response = httpx.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
        json={
            "model": os.environ.get("ORGFLOW_LLM_MODEL", "gpt-4o-mini"),
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "Return a JSON object with schema and workflow keys. "
                 "Use OrgFlow FormSchema and WorkflowDefinition shapes, with fields and nodes. "
                 "Provide eight boundaryCases with values and expectedValid; optional expectedNode "
                 "names the initial node ID. Never invent executable code; use formula expressions."},
                {"role": "user", "content": text},
            ],
        },
        timeout=10,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


def _boundary_cases(fields, threshold):
    keys = {field["key"] for field in fields}
    discount = next((field["max"] for field in fields if field["key"] == "discount"), None)
    base = {"amount": threshold}
    if "exclusiveSource" in keys:
        base.update(exclusiveSource="no", sourceReason="")
    if discount is not None:
        base["discount"] = discount
    extra = (
        [({"discount": 0}, True, "end"), ({"discount": discount + 1}, False, None)]
        if discount is not None else
        [({"amount": threshold + 2}, True, "countersign"), ({"amount": None}, False, None)]
    )
    if "exclusiveSource" in keys:
        extra = [extra[-1], ({"exclusiveSource": "yes", "sourceReason": [{"name": "sandbox-upload.pdf", "size": 1}]}, True, "end")]
    return [
        {"values": {**base, **change}, "expectedValid": valid, "expectedNode": node}
        for change, valid, node in [
            ({}, True, "end"), ({"amount": 0}, True, "end"),
            ({"amount": threshold + 1}, True, "countersign"),
            ({"amount": -1}, False, None), ({"amount": "invalid"}, False, None),
            ({"amount": max(0, threshold - 0.01)}, True, "end"),
            *extra,
        ]
    ]


def _validate(candidate, workspace_id, threshold=None):
    schema, workflow = candidate.get("schema"), candidate.get("workflow")
    if not isinstance(schema, dict) or not isinstance(workflow, dict):
        raise ValueError("Compiler output must contain a schema and workflow")
    for entity, keys in [(schema, ("id", "code", "title")), (workflow, ("id", "name"))]:
        if any(not isinstance(entity.get(key), str) or not entity[key].strip() for key in keys):
            raise ValueError("Incomplete compiler output metadata")
    if not schema.get("fields"):
        raise ValueError("Compiler output must contain form fields")
    schema = {**schema, "workspaceId": workspace_id}
    workflow = {**workflow, "workspaceId": workspace_id, "formSchemaId": schema["id"]}
    order, plans = compile_form(schema)
    errors = verify_workflow(workflow)
    if errors:
        raise ValueError("; ".join(errors))
    fixtures = (_boundary_cases(schema["fields"], threshold) if threshold is not None
                else candidate.get("boundaryCases"))
    if not isinstance(fixtures, list) or len(fixtures) != 8:
        raise ValueError("Exactly eight boundary test submissions are required")
    if len({json.dumps(f["values"], sort_keys=True) for f in fixtures}) < 4:
        raise ValueError("Boundary test submissions must exercise distinct inputs")
    if not any(f.get("expectedValid") is True for f in fixtures):
        raise ValueError("At least one boundary submission must be valid")
    applicant = {"id": "sandbox_applicant", "name": "Sandbox applicant", "workspaceId": workspace_id}
    reports = []
    for index, fixture in enumerate(fixtures):
        values = dict(fixture["values"])
        if fixture.get("expectedValid") and values.get("exclusiveSource") == "yes" and not values.get("sourceReason"):
            values["sourceReason"] = [{"name": "sandbox-upload.pdf", "size": 1}]
        values, errors = evaluate_and_validate_form(schema, values)
        if fixture.get("expectedValid") is not (not errors):
            raise ValueError(f"Boundary case {index + 1}: unexpected validation result")
        ticket = None
        initial_node = None
        if not errors:
            ticket = build_new_ticket(
                ticket_id=f"sandbox_{index}", workspace_id=workspace_id, form_schema_id=schema["id"],
                form_version=1, workflow=workflow, title="Boundary case", applicant=applicant, values=values,
            )
            initial_node = ticket["currentNodeId"]
            if fixture.get("expectedNode") and initial_node != fixture["expectedNode"]:
                raise ValueError(f"Boundary case {index + 1}: unexpected routing")
            while ticket["status"] == "in_review":
                approvers = ticket["currentAssignees"]
                if not approvers:
                    raise ValueError(f"Boundary case {index + 1}: no available approver")
                ticket = apply_ticket_transition(
                    ticket=ticket, workflow=workflow, actor={**applicant, "id": approvers[0]},
                    action="approve", comment="Compiler sandbox",
                )
            if ticket["status"] != "approved":
                raise ValueError(f"Boundary case {index + 1}: workflow did not complete")
        reports.append({**fixture, "evaluated": values, "errors": errors, "initialNode": initial_node,
                        "status": ticket["status"] if ticket else "invalid",
                        "auditActions": [entry["action"] for entry in ticket["auditLogs"]] if ticket else []})
    return {"schema": schema, "workflow": workflow,
            "formulas": {field["key"]: field["computedExpr"] for field in order if field.get("computedExpr")},
            "gates": {"schema": True, "ast": True, "dag": True},
            "formulaOrder": [field["key"] for field in order],
            "subtableOrder": {key: [field["key"] for field in cols] for key, cols in plans.items()},
            "boundaryCases": reports, "publishable": True}
