"""Concurrent tenant-isolation and workflow transition simulation."""

from __future__ import annotations

import concurrent.futures
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workflow_service import WorkflowTransitionError, apply_ticket_transition, build_new_ticket
from app.workflow_verifier import verify_workflow

MEMBERS = 50
TENANTS = ("ws_nebula", "ws_harbor", "ws_cyan")
SUBMISSIONS = 500
FLOWS = 10


def run_simulation(seed=20261130):
    import random
    rng = random.Random(seed)
    workflows = [{
        "id": f"wf_{i}", "workspaceId": TENANTS[i % len(TENANTS)], "formSchemaId": f"s_{i}",
        "nodes": [
            {"id": "start", "name": "Start", "kind": "start", "nextNodeId": "review"},
            {"id": "review", "name": "Review", "kind": "parallel_countersign",
             "assigneeIds": [f"member_{(i * 5) % MEMBERS}", f"member_{(i * 5 + 1) % MEMBERS}"],
             "passRatio": 0.5, "countersignPolicy": "ratio", "nextNodeId": "end"},
            {"id": "end", "name": "End", "kind": "end"},
        ],
    } for i in range(FLOWS)]
    assert all(not verify_workflow(workflow) for workflow in workflows)

    def one(index):
        workflow = workflows[index % FLOWS]
        workspace = workflow["workspaceId"]
        applicant = {"id": f"member_{(index + 2) % MEMBERS}", "name": "虚构成员",
                     "workspaceId": workspace}
        ticket = build_new_ticket(workspace_id=workspace, form_schema_id=workflow["formSchemaId"],
                                  form_version=1, workflow=workflow, title=f"request-{index}",
                                  applicant=applicant, values={"index": index}, now_iso="2026-01-01T00:00:00Z")
        actor_id = ticket["currentAssignees"][0]
        actor = {"id": actor_id, "name": "审批成员", "workspaceId": workspace}
        ticket = apply_ticket_transition(ticket=ticket, workflow=workflow, actor=actor,
                                         action="approve", comment="通过", now_iso="2026-01-01T00:01:00Z")
        errors = []
        foreign = {"id": "outsider", "name": "越权探测", "workspaceId": TENANTS[(TENANTS.index(workspace) + 1) % 3]}
        try:
            apply_ticket_transition(ticket=ticket, workflow=workflow, actor=foreign,
                                    action="approve", comment="deny")
            errors.append("cross-tenant transition allowed")
        except WorkflowTransitionError:
            pass
        return (ticket["status"] == "approved", len(ticket["auditLogs"]) == 2, errors, ticket["id"])

    started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=MEMBERS) as pool:
        results = list(pool.map(one, range(SUBMISSIONS)))
    elapsed = time.perf_counter() - started
    report = {
        "seed": seed, "virtualMembers": MEMBERS, "tenants": len(TENANTS),
        "workflowTemplates": FLOWS, "concurrentSubmissions": SUBMISSIONS,
        "approved": sum(result[0] for result in results),
        "auditLogsExpected": SUBMISSIONS * 2,
        "auditLogsWritten": sum(2 for result in results if result[1]),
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
