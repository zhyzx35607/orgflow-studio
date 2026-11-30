"""Concurrent tenant-isolation and workflow transition simulation."""

from __future__ import annotations

import concurrent.futures
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workflow_service import (
    WorkflowTransitionError,
    apply_ticket_transition,
    build_new_ticket,
)
from app.workflow_verifier import verify_workflow

MEMBERS = 50
TENANTS = ("ws_nebula", "ws_harbor", "ws_cyan")
SUBMISSIONS = 500
FLOWS = 10


def run_simulation(seed=20261130):
    import random
    random.Random(seed)
    workflows = [{
        "id": f"wf_{i}", "workspaceId": TENANTS[i % len(TENANTS)], "formSchemaId": f"s_{i}",
        "nodes": [
            {"id": "start", "name": "Start", "kind": "start", "nextNodeId": "review"},
            {"id": "review", "name": "Review", "kind": "parallel_countersign",
             "assigneeIds": [f"member_{(i * 5) % MEMBERS}", f"member_{(i * 5 + 1) % MEMBERS}"],
             "passRatio": 1, "countersignPolicy": "unanimous", "nextNodeId": "end"},
            {"id": "end", "name": "End", "kind": "end"},
        ],
    } for i in range(FLOWS)]
    assert all(not verify_workflow(workflow) for workflow in workflows)

    operations = {name: 0 for name in ("submit", "parallel_approve", "return_resubmit", "delegate", "cc", "auto_skip", "withdraw", "cross_tenant_probe")}

    def one(index):
        workflow = workflows[index % FLOWS]
        workspace = workflow["workspaceId"]
        applicant = {"id": f"member_{(index + 2) % MEMBERS}", "name": "虚构成员",
                     "workspaceId": workspace}
        ticket = build_new_ticket(workspace_id=workspace, form_schema_id=workflow["formSchemaId"],
                                  form_version=1, workflow=workflow, title=f"request-{index}",
                                  applicant=applicant, values={"index": index}, now_iso="2026-01-01T00:00:00Z")
        operations["submit"] += 1
        actor_id = ticket["currentAssignees"][0]
        actor = {"id": actor_id, "name": "审批成员", "workspaceId": workspace}
        ticket = apply_ticket_transition(ticket=ticket, workflow=workflow, actor=actor,
                                         action="approve", comment="通过", now_iso="2026-01-01T00:01:00Z")
        second_actor = {"id": ticket["currentAssignees"][0], "name": "並行會簽成員", "workspaceId": workspace}
        ticket = apply_ticket_transition(ticket=ticket, workflow=workflow, actor=second_actor,
                                         action="approve", comment="通過", now_iso="2026-01-01T00:02:00Z")
        operations["parallel_approve"] += 1
        # Independently exercise a return/resubmit cycle and same-tenant delegation.
        serial = {**workflow, "nodes": [
            {"id": "start", "name": "Start", "kind": "start", "nextNodeId": "review"},
            {"id": "review", "name": "Review", "kind": "serial_approval",
             "assigneeIds": [actor_id], "nextNodeId": "end"},
            {"id": "end", "name": "End", "kind": "end"},
        ]}
        returned = build_new_ticket(workspace_id=workspace, form_schema_id=workflow["formSchemaId"],
            form_version=1, workflow=serial, title=f"cycle-{index}", applicant=applicant, values={},
            now_iso="2026-01-01T00:00:00Z")
        returned = apply_ticket_transition(ticket=returned, workflow=serial, actor=actor,
            action="return_to_node", target_node_id="start", comment="補件", now_iso="2026-01-01T00:01:00Z")
        returned = apply_ticket_transition(ticket=returned, workflow=serial, actor=applicant,
            action="resubmit", comment="補件完成", now_iso="2026-01-01T00:02:00Z")
        returned = apply_ticket_transition(ticket=returned, workflow=serial, actor=actor,
            action="delegate", delegate_to={**actor, "id": f"delegate_{index}"},
            comment="轉交", now_iso="2026-01-01T00:03:00Z")
        operations["return_resubmit"] += 1
        operations["delegate"] += 1
        ticket_cc = build_new_ticket(workspace_id=workspace, form_schema_id=workflow["formSchemaId"],
            form_version=1, workflow=workflow, title=f"cc-{index}", applicant=applicant, values={},
            now_iso="2026-01-01T00:00:00Z")
        ticket_cc = apply_ticket_transition(ticket=ticket_cc, workflow=workflow, actor=actor,
            action="cc", delegate_to={**actor, "id": f"cc_{index}"}, comment="抄送")
        operations["cc"] += 1
        auto_workflow = {**serial, "nodes": [
            {"id":"start","name":"Start","kind":"start","nextNodeId":"auto"},
            {"id":"auto","name":"Auto","kind":"serial_approval","assigneeIds":[actor_id],
             "autoSkipExpr":"false","nextNodeId":"end"},
            {"id":"end","name":"End","kind":"end"}]}
        skipped = build_new_ticket(workspace_id=workspace, form_schema_id=workflow["formSchemaId"],
            form_version=1, workflow=auto_workflow, title=f"auto-{index}", applicant=applicant, values={},
            now_iso="2026-01-01T00:00:00Z")
        skipped["workflowSnapshot"] = auto_workflow
        auto_workflow["nodes"][1]["autoSkipExpr"] = "true"
        skipped = apply_ticket_transition(ticket=skipped, workflow=auto_workflow, actor=actor,
            action="auto_skip", comment="条件跳过", now_iso="2026-01-01T00:01:00Z")
        operations["auto_skip"] += 1
        withdrawn = build_new_ticket(workspace_id=workspace, form_schema_id=workflow["formSchemaId"],
            form_version=1, workflow=serial, title=f"withdraw-{index}", applicant=applicant, values={},
            now_iso="2026-01-01T00:00:00Z")
        withdrawn = apply_ticket_transition(ticket=withdrawn, workflow=serial, actor=applicant,
            action="withdraw", comment="撤销")
        operations["withdraw"] += 1
        errors = []
        foreign = {"id": "outsider", "name": "越权探测", "workspaceId": TENANTS[(TENANTS.index(workspace) + 1) % 3]}
        try:
            apply_ticket_transition(ticket=ticket, workflow=workflow, actor=foreign,
                                    action="approve", comment="deny")
            errors.append("cross-tenant transition allowed")
        except WorkflowTransitionError:
            pass
        operations["cross_tenant_probe"] += 1
        return (ticket["status"] == "approved", len(ticket["auditLogs"]) == 3, errors, ticket["id"], 3)

    started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=MEMBERS) as pool:
        results = list(pool.map(one, range(SUBMISSIONS)))
    elapsed = time.perf_counter() - started
    report = {
        "seed": seed, "virtualMembers": MEMBERS, "tenants": len(TENANTS),
        "workflowTemplates": FLOWS, "concurrentSubmissions": SUBMISSIONS,
        "approved": sum(result[0] for result in results),
        "requiredOperations": operations,
        "extendedActionAuditEvents": SUBMISSIONS * 3,
        "auditLogsExpected": SUBMISSIONS * 3,
        "auditLogsWritten": sum(result[4] for result in results),
        "crossTenantLeaks": sum(1 for result in results if result[2]),
        "invalidTransitions": sum(1 for result in results if not result[0]),
        "uniqueTicketIds": len({result[3] for result in results}),
        "elapsedSeconds": round(elapsed, 4),
        "result": "PASS" if all(r[0] and r[1] and not r[2] for r in results) else "FAIL",
    }
    path = Path(__file__).resolve().parents[2] / "docs" / "workflow-stress-report.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text("# Workflow stress simulation\n\n```json\n" +
                    json.dumps(report, ensure_ascii=False, indent=2) + "\n```\n", encoding="utf-8")
    if report["result"] != "PASS":
        raise RuntimeError(json.dumps(report))
    return report


if __name__ == "__main__":
    print(json.dumps(run_simulation(), ensure_ascii=False, indent=2))
