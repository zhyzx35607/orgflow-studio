# Workflow stress simulation

Run from the repository root with `python -m backend.benchmarks.workflow_sim`. Every submission traverses a two-vote countersign and a final approval after being returned, resubmitted, and transferred. A foreign actor attempts to approve while the first slot is open. The report reconciles event order, actors, ticket and tenant IDs, and audit ID uniqueness.

```json
{
  "virtualMembers": 50,
  "tenants": 3,
  "workflowTemplates": 10,
  "concurrentSubmissions": 500,
  "approved": 500,
  "scenarioPassCounts": {
    "cross_tenant_denied": 500,
    "return_resubmit": 500,
    "transfer": 500,
    "parallel_countersign": 500
  },
  "auditLogsExpected": 3500,
  "auditLogsWritten": 3500,
  "auditMismatchedTickets": 0,
  "uniqueAuditIds": 3500,
  "crossTenantLeaks": 0,
  "invalidTransitions": 0,
  "uniqueTicketIds": 500,
  "failures": [],
  "elapsedSeconds": 0.4175,
  "result": "PASS"
}
```
