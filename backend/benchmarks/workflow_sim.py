"""Concurrent tenant-isolation and workflow transition simulation."""

from __future__ import annotations

import concurrent.futures
import json
import time
from collections import Counter, defaultdict
from pathlib import Path
from threading import Barrier

from backend.app.workflow_service import (
    WorkflowTransitionError,
    apply_ticket_transition,
    build_new_ticket,
)
from backend.app.workflow_verifier import verify_workflow

MEMBERS = 50
TENANTS = ("ws_nebula", "ws_harbor", "ws_cyan")
SUBMISSIONS = 500
FLOWS = 10


def run_simulation():
    workflows = [{
        "id": f"wf_{i}", "workspaceId": TENANTS[i % len(TENANTS)], "formSchemaId": f"s_{i}",
        "nodes": [
            {"id": "start", "name": "Start", "kind": "start", "nextNodeId": "review"},
            {"id": "review", "name": "Review", "kind": "parallel_countersign",
             "assigneeIds": [f"member_{i * 5}", f"member_{i * 5 + 1}"],
             "passRatio": 1, "countersignPolicy": "unanimous", "nextNodeId": "final"},
            {"id": "final", "name": "Final review", "kind": "serial_approval",
             "assigneeIds": [f"member_{i * 5 + 4}"], "nextNodeId": "end"},
            {"id": "end", "name": "End", "kind": "end"},
        ],
    } for i in range(FLOWS)]
    for workflow in workflows:
        assert not verify_workflow(workflow)

    first_wave = Barrier(MEMBERS, timeout=30)

    def one(index):
        if index < MEMBERS:
            first_wave.wait()
        flow_index = index % FLOWS
        workflow = workflows[flow_index]
        workspace = workflow["workspaceId"]
        first, second, applicant, replacement, final = [
            {"id": f"member_{flow_index * 5 + slot}", "name": "Simulation member", "workspaceId": workspace}
            for slot in range(5)
        ]
        now = "2026-01-01T00:00:00Z"
        ticket = build_new_ticket(workspace_id=workspace, form_schema_id=workflow["formSchemaId"],
                                  form_version=1, workflow=workflow, title=f"request-{index}",
                                  applicant=applicant, values={"index": index}, now_iso=now)

        def act(actor, action, **kwargs):
            return apply_ticket_transition(ticket=ticket, workflow=workflow, actor=actor,
                                           action=action, comment=action, now_iso=now, **kwargs)

        expected = [("submit", applicant["id"])]
        scenarios = []
        foreign = {**first, "workspaceId": TENANTS[(TENANTS.index(workspace) + 1) % len(TENANTS)]}
        try:
            act(foreign, "approve")
        except WorkflowTransitionError as error:
            if str(error) == "Cross-workspace workflow access denied":
                scenarios.append("cross_tenant_denied")
        assert ticket["status"] == "in_review" and ticket["currentNodeId"] == "review"

        ticket = act(first, "return_to_node", target_node_id="start")
        assert ticket["status"] == "returned" and ticket["currentAssignees"] == [applicant["id"]]
        ticket = act(applicant, "resubmit")
        assert ticket["status"] == "in_review" and ticket["currentNodeId"] == "review"
        expected.extend([("return_to_node", first["id"]), ("resubmit", applicant["id"])])
        scenarios.append("return_resubmit")

        ticket = act(first, "delegate", delegate_to=replacement)
        assert set(ticket["currentAssignees"]) == {replacement["id"], second["id"]}
        assert ticket["auditLogs"][-1].get("delegateToId") == replacement["id"]
        expected.append(("delegate", first["id"]))
        scenarios.append("transfer")

        ticket = act(replacement, "approve")
        assert ticket["currentNodeId"] == "review" and ticket["currentAssignees"] == [second["id"]]
        ticket = act(second, "approve")
        assert ticket["status"] == "in_review" and ticket["currentNodeId"] == "final"
        expected.extend([("approve", replacement["id"]), ("approve", second["id"])])
        scenarios.append("parallel_countersign")

        ticket = act(final, "approve")
        assert ticket["status"] == "approved" and ticket["currentNodeId"] == "end"
        expected.append(("approve", final["id"]))
        return ticket, expected, scenarios

    started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=MEMBERS) as pool:
        futures = [pool.submit(one, index) for index in range(SUBMISSIONS)]
    results, failures = [], []
    for index, future in enumerate(futures):
        try:
            results.append(future.result())
        except (AssertionError, WorkflowTransitionError) as error:
            failures.append({"submission": index, "error": str(error) or "Unexpected transition or audit state"})

    scenarios = Counter()
    by_tenant = defaultdict(Counter)
    expected_submissions = Counter(workflows[index % FLOWS]["workspaceId"] for index in range(SUBMISSIONS))
    audit_ids = set()
    actors = Counter()
    templates = Counter()
    replay = {}
    audit_expected = audit_written = audit_mismatches = 0
    for ticket, expected, passed in results:
        scenarios.update(passed)
        audit = ticket["auditLogs"]
        workflow_id = ticket["workflowId"]
        templates[workflow_id] += 1
        actors.update(entry["actorId"] for entry in audit)
        replay.setdefault(workflow_id, {
            "workflowId": workflow_id, "workspaceId": ticket["workspaceId"],
            "events": [{"action": entry["action"], "actorId": entry["actorId"]} for entry in audit],
        })
        tenant = by_tenant[ticket["workspaceId"]]
        tenant["approved"] += 1
        tenant["auditLogsWritten"] += len(audit)
        tenant["crossTenantDenials"] += "cross_tenant_denied" in passed
        audit_expected += len(expected)
        audit_written += len(audit)
        audit_ids.update(entry["id"] for entry in audit)
        audit_mismatches += (
            [(entry["action"], entry["actorId"]) for entry in audit] != expected
            or any(entry["ticketId"] != ticket["id"] or entry["workspaceId"] != ticket["workspaceId"]
                   for entry in audit)
        )

    unique_tickets = len({ticket["id"] for ticket, _, _ in results})
    cross_tenant_leaks = len(results) - scenarios["cross_tenant_denied"]
    tenant_coverage = {
        workspace: {"submissions": count, "auditLogsExpected": count * 7, **by_tenant[workspace]}
        for workspace, count in expected_submissions.items()
    }
    assert set(tenant_coverage) == set(TENANTS)
    tenants_reconciled = all(
        tenant["submissions"] == tenant.get("approved") == tenant.get("crossTenantDenials")
        and tenant["auditLogsExpected"] == tenant.get("auditLogsWritten")
        for tenant in tenant_coverage.values()
    )
    coverage_reconciled = (
        templates == Counter(workflows[index % FLOWS]["id"] for index in range(SUBMISSIONS))
        and set(actors) == {f"member_{index}" for index in range(MEMBERS)}
    )
    passed = (
        coverage_reconciled and tenants_reconciled and unique_tickets == SUBMISSIONS
        and not failures and not cross_tenant_leaks and not audit_mismatches
        and len(audit_ids) == audit_written == audit_expected == SUBMISSIONS * 7
        and scenarios == dict.fromkeys(
            ("cross_tenant_denied", "return_resubmit", "transfer", "parallel_countersign"), SUBMISSIONS
        )
    )
    report = {
        "virtualMembers": MEMBERS, "tenants": len(TENANTS), "workflowTemplates": FLOWS,
        "concurrentSubmissions": SUBMISSIONS, "approved": len(results),
        "scenarioPassCounts": dict(scenarios), "byTenant": tenant_coverage,
        "submissionsByTemplate": dict(templates), "auditEventsByActor": dict(actors),
        "auditLogsExpected": SUBMISSIONS * 7, "auditLogsWritten": audit_written,
        "auditMismatchedTickets": audit_mismatches, "uniqueAuditIds": len(audit_ids),
        "crossTenantLeaks": cross_tenant_leaks, "invalidTransitions": len(failures),
        "uniqueTicketIds": unique_tickets, "failures": failures,
        "elapsedSeconds": round(time.perf_counter() - started, 4),
        "result": "PASS" if passed else "FAIL",
    }
    path = Path(__file__).resolve().parents[2] / "docs" / "workflow-stress-report.md"
    replay_path = path.parents[1] / "fixtures" / "workflow-replay.json"
    replay_path.write_text(json.dumps(list(replay.values()), indent=2) + "\n", encoding="utf-8")
    path.write_text("# Workflow stress simulation\n\n"
                    "Run from the repository root with `python -m backend.benchmarks.workflow_sim`. "
                    "Every submission traverses a two-vote countersign and a final approval after "
                    "being returned, resubmitted, and transferred. A foreign actor attempts to approve "
                    "while the first slot is open. The report reconciles event order, actors, "
                    "ticket and tenant IDs, and audit ID uniqueness.\n\n"
                    "```json\n" + json.dumps(report, indent=2) + "\n```\n", encoding="utf-8")
    if not passed:
        raise RuntimeError(json.dumps(report))
    return report


if __name__ == "__main__":
    print(json.dumps(run_simulation(), indent=2))
