# Workflow stress simulation

```json
{
  "seed": 20261130,
  "virtualMembers": 50,
  "tenants": 3,
  "workflowTemplates": 10,
  "concurrentSubmissions": 500,
  "approved": 500,
  "requiredOperations": {
    "submit": 500,
    "parallel_approve": 500,
    "return_resubmit": 500,
    "delegate": 500,
    "cc": 500,
    "auto_skip": 500,
    "withdraw": 500,
    "cross_tenant_probe": 500
  },
  "extendedActionAuditEvents": 1500,
  "auditLogsExpected": 1500,
  "auditLogsWritten": 1500,
  "crossTenantLeaks": 0,
  "invalidTransitions": 0,
  "uniqueTicketIds": 500,
  "elapsedSeconds": 0.7041,
  "result": "PASS"
}
```
