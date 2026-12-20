import type {
  ApprovalActionType,
  AuditLogEntry,
  TicketStatus,
  WorkflowDefinition,
  WorkflowTicket,
  WorkspaceMember,
} from '../types/domain';

const STATUS_LABELS: Record<TicketStatus, string> = {
  draft: '草稿',
  in_review: '审批流转中',
  returned: '已退回待修改',
  approved: '已批准归档',
  rejected: '已驳回终止',
  withdrawn: '已撤销',
};

const ACTION_LABELS: Record<ApprovalActionType, string> = {
  submit: '提交',
  approve: '通过',
  reject: '驳回',
  return_to_node: '退回节点',
  delegate: '转交',
  resubmit: '重新提交',
  withdraw: '撤销',
  add_approver: '加签',
  cc: '抄送',
  auto_skip: '自动跳过',
};

function getActionResult(event: AuditLogEntry): string {
  switch (event.action) {
    case 'submit':
      return '已提交';
    case 'approve':
      return '已提交通过意见';
    case 'reject':
      return '已驳回';
    case 'return_to_node':
      return '已退回';
    case 'delegate':
      return '已转交';
    case 'resubmit':
      return '已重新提交';
    case 'withdraw':
      return '已撤销';
    case 'add_approver':
      return '已加签';
    case 'cc':
      return '已抄送';
    case 'auto_skip':
      return '已自动跳过';
  }
}

function getWorkflowName(
  ticket: WorkflowTicket,
  workflow: WorkflowDefinition | undefined,
): string {
  if (ticket.workflowSnapshot?.name) return ticket.workflowSnapshot.name;
  if (
    workflow?.id === ticket.workflowId &&
    workflow.workspaceId === ticket.workspaceId &&
    workflow.name
  ) {
    return workflow.name;
  }
  return ticket.workflowId || '未提供';
}

function getMemberName(
  memberId: string,
  ticket: WorkflowTicket,
  members: WorkspaceMember[],
): string {
  const member = members.find(
    (candidate) => candidate.id === memberId && candidate.workspaceId === ticket.workspaceId,
  );
  return member?.name || `成员编号 ${memberId}`;
}

function formatTimestamp(value: string): string {
  if (!value) return '时间缺失';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN');
}

function formatAuditEvent(
  event: AuditLogEntry,
  index: number,
  ticket: WorkflowTicket,
  members: WorkspaceMember[],
): string {
  const actorName = event.actorName || getMemberName(event.actorId, ticket, members);
  const nodeName = event.nodeName || event.nodeId || '未记录节点';
  const action = ACTION_LABELS[event.action] || event.action;
  const lines = [
    `${index + 1}. **${formatTimestamp(event.createdAt)}**｜节点「${nodeName}」｜步骤状态：${getActionResult(event)}｜操作人：${actorName}｜动作：${action}`,
  ];
  if (event.comment) {
    lines.push('   - 意见：');
    lines.push(...event.comment.split('\n').map((line) => `     ${line}`));
  }
  return lines.join('\n');
}

export function formatWorkflowHandoffReport(
  ticket: WorkflowTicket,
  workflow?: WorkflowDefinition,
  members: WorkspaceMember[] = [],
): string {
  const ticketWorkflow = ticket.workflowSnapshot ?? (
    workflow?.id === ticket.workflowId && workflow.workspaceId === ticket.workspaceId
      ? workflow
      : undefined
  );
  const lines = [
    '# 审批运行交接报告',
    '',
    `- **流程名称：** ${getWorkflowName(ticket, workflow)}`,
    `- **工单/运行标识：** ${ticket.id}`,
    `- **工单状态：** ${STATUS_LABELS[ticket.status]}`,
    '',
    '本报告汇总工单当前状态和系统已记录的实际步骤操作。以下按记录顺序展示；每条步骤状态只描述该条记录的实际动作。并行会签中，单人通过仅表示其提交了通过意见，不代表节点全部完成。未在记录中出现的节点不会被标为已执行或未执行。',
  ];

  if (ticket.status === 'in_review') {
    const currentNodeName = ticketWorkflow?.nodes.find(
      (node) => node.id === ticket.currentNodeId,
    )?.name;
    lines.push(
      '',
      '## 当前待处理',
      '',
      `- **节点：** ${currentNodeName || ticket.currentNodeId || '未提供'}`,
      `- **负责人：** ${ticket.currentAssignees.length > 0
        ? ticket.currentAssignees.map((id) => getMemberName(id, ticket, members)).join('、')
        : '未分配'}`,
    );
  }

  lines.push('', `## 实际步骤与结果（按记录顺序，共 ${ticket.auditLogs.length} 条记录）`, '');
  if (ticket.auditLogs.length === 0) {
    lines.push('暂无已记录的步骤操作。');
  } else {
    ticket.auditLogs.forEach((event, index) => {
      if (index > 0) lines.push('');
      lines.push(formatAuditEvent(event, index, ticket, members));
    });
  }

  return lines.join('\n');
}

export function downloadWorkflowHandoffReport(
  ticket: WorkflowTicket,
  workflow?: WorkflowDefinition,
  members: WorkspaceMember[] = [],
): void {
  const report = formatWorkflowHandoffReport(ticket, workflow, members);
  const blob = new Blob([report], { type: 'text/markdown;charset=utf-8' });
  const downloadUrl = URL.createObjectURL(blob);
  const downloadLink = document.createElement('a');
  const safeTicketId = ticket.id.replace(/[^a-zA-Z0-9._-]/g, '-') || 'ticket';

  downloadLink.href = downloadUrl;
  downloadLink.download = `workflow-handoff-${safeTicketId}.md`;
  document.body.appendChild(downloadLink);
  downloadLink.click();
  downloadLink.remove();
  window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 0);
}
