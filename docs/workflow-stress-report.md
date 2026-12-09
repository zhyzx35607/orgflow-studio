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
  "byTenant": {
    "ws_nebula": {
      "submissions": 200,
      "auditLogsExpected": 1400,
      "approved": 200,
      "auditLogsWritten": 1400,
      "crossTenantDenials": 200
    },
    "ws_harbor": {
      "submissions": 150,
      "auditLogsExpected": 1050,
      "approved": 150,
      "auditLogsWritten": 1050,
      "crossTenantDenials": 150
    },
    "ws_cyan": {
      "submissions": 150,
      "auditLogsExpected": 1050,
      "approved": 150,
      "auditLogsWritten": 1050,
      "crossTenantDenials": 150
    }
  },
  "submissionsByTemplate": {
    "wf_0": 50,
    "wf_1": 50,
    "wf_2": 50,
    "wf_3": 50,
    "wf_4": 50,
    "wf_5": 50,
    "wf_6": 50,
    "wf_7": 50,
    "wf_8": 50,
    "wf_9": 50
  },
  "auditEventsByActor": {
    "member_2": 100,
    "member_0": 100,
    "member_3": 50,
    "member_1": 50,
    "member_4": 50,
    "member_7": 100,
    "member_5": 100,
    "member_8": 50,
    "member_6": 50,
    "member_9": 50,
    "member_12": 100,
    "member_10": 100,
    "member_13": 50,
    "member_11": 50,
    "member_14": 50,
    "member_17": 100,
    "member_15": 100,
    "member_18": 50,
    "member_16": 50,
    "member_19": 50,
    "member_22": 100,
    "member_20": 100,
    "member_23": 50,
    "member_21": 50,
    "member_24": 50,
    "member_27": 100,
    "member_25": 100,
    "member_28": 50,
    "member_26": 50,
    "member_29": 50,
    "member_32": 100,
    "member_30": 100,
    "member_33": 50,
    "member_31": 50,
    "member_34": 50,
    "member_37": 100,
    "member_35": 100,
    "member_38": 50,
    "member_36": 50,
    "member_39": 50,
    "member_42": 100,
    "member_40": 100,
    "member_43": 50,
    "member_41": 50,
    "member_44": 50,
    "member_47": 100,
    "member_45": 100,
    "member_48": 50,
    "member_46": 50,
    "member_49": 50
  },
  "auditLogsExpected": 3500,
  "auditLogsWritten": 3500,
  "auditMismatchedTickets": 0,
  "uniqueAuditIds": 3500,
  "crossTenantLeaks": 0,
  "invalidTransitions": 0,
  "uniqueTicketIds": 500,
  "failures": [],
  "elapsedSeconds": 3.3024,
  "result": "PASS"
}
```
