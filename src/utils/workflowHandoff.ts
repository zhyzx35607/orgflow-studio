import { outgoing } from '../engine/workflowVerifier';
import type { WorkflowDefinition, WorkflowNode, WorkspaceMember } from '../types/domain';

const nodeKindLabels: Record<WorkflowNode['kind'], string> = {
  start: '开始',
  serial_approval: '串行审批',
  parallel_countersign: '并行会签',
  condition_gateway: '条件网关',
  end: '结束',
};

const missingValue = '未填写';

function recordedText(value: string | number | undefined): string {
  return value === undefined || String(value).trim() === '' ? missingValue : String(value);
}

function markdownText(value: string | number | undefined): string {
  return recordedText(value)
    .replace(/[&<>"'\\`|\[\]*_{}#~!()\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g,
      (character) => `&#${character.charCodeAt(0)};`)
    .replace(/\r\n|[\r\n\u2028\u2029]/g, '<br>');
}

function mermaidText(value: string | number | undefined): string {
  return recordedText(value)
    .replace(/[&#<>"'\\`|\[\]{}()\u0000-\u0009\u000b\u000c\u000e-\u001f\u007f]/g,
      (character) => `#${character.charCodeAt(0)};`)
    .replace(/\r\n|[\r\n\u2028\u2029]/g, '<br/>');
}

function mermaidDiagram(workflow: WorkflowDefinition): string[] {
  const aliases = new Map(workflow.nodes.map((node, index) => [node.id, `node_${index}`]));
  const missingAliases = new Map<string, string>();
  const declarations = workflow.nodes.map((node, index) => {
    const label = `${mermaidText(node.name)}<br/>ID：${mermaidText(node.id)}`;
    const shape = node.kind === 'condition_gateway'
      ? `{"${label}"}`
      : node.kind === 'start' || node.kind === 'end'
        ? `(["${label}"])`
        : `["${label}"]`;
    return `  node_${index}${shape}`;
  });
  const edges: string[] = [];
  const targetAlias = (targetId: string): string => {
    const knownAlias = aliases.get(targetId);
    if (knownAlias) return knownAlias;
    const existingAlias = missingAliases.get(targetId);
    if (existingAlias) return existingAlias;
    const alias = `missing_${missingAliases.size}`;
    missingAliases.set(targetId, alias);
    declarations.push(`  ${alias}["未找到节点<br/>ID：${mermaidText(targetId)}"]`);
    return alias;
  };

  workflow.nodes.forEach((node, index) => {
    const source = `node_${index}`;
    const forwardTargets = outgoing(node);
    if (node.kind === 'condition_gateway') {
      const [defaultTarget, ...branchTargets] = forwardTargets;
      branchTargets.forEach((targetId, branchIndex) => {
        const branch = node.branches?.[branchIndex];
        if (!branch) return;
        const label = `分支：${mermaidText(branch.label)}；条件：${mermaidText(branch.expression)}；优先级：${mermaidText(branch.priority)}；ID：${mermaidText(branch.id)}`;
        edges.push(`  ${source} -->|"${label}"| ${targetAlias(targetId)}`);
      });
      if (defaultTarget) {
        edges.push(`  ${source} -->|"默认分支"| ${targetAlias(defaultTarget)}`);
      }
    } else {
      for (const targetId of forwardTargets) {
        if (targetId) edges.push(`  ${source} --> ${targetAlias(targetId)}`);
      }
    }
    for (const targetId of node.allowReturnToNodeIds ?? []) {
      edges.push(`  ${source} -.->|"允许退回（配置）"| ${targetAlias(targetId)}`);
    }
  });

  return ['```mermaid', 'flowchart TD', ...declarations, ...edges, '```'];
}

export function exportWorkflowHandoffMarkdown(
  workflow: WorkflowDefinition,
  members: WorkspaceMember[],
): string {
  const membersById = new Map(members
    .filter((member) => member.workspaceId === workflow.workspaceId)
    .map((member) => [member.id, member]));
  const nodesById = new Map(workflow.nodes.map((node) => [node.id, node]));
  const nodeReference = (targetId: string | undefined): string => {
    if (!targetId) return missingValue;
    const target = nodesById.get(targetId);
    return target
      ? `${markdownText(target.name)}（ID：${markdownText(targetId)}）`
      : `${markdownText(targetId)}（未找到节点）`;
  };
  const lines = [
    `# ${markdownText(workflow.name)}交接文档`,
    '',
    '## 流程概况',
    '',
    '| 配置项 | 已记录内容 |',
    '| --- | --- |',
    `| 流程 ID | ${markdownText(workflow.id)} |`,
    `| 流程名称 | ${markdownText(workflow.name)} |`,
    `| 工作区 ID | ${markdownText(workflow.workspaceId)} |`,
    `| 表单 ID | ${markdownText(workflow.formSchemaId)} |`,
    `| 版本 | ${markdownText(workflow.version)} |`,
    `| 流程说明 | ${markdownText(workflow.description)} |`,
    `| 节点数 | ${workflow.nodes.length} |`,
    '',
    '## 阅读说明',
    '',
    '- 本文仅导出传入流程的已记录配置，不推断负责人，不补写节点操作说明。',
    '- 节点按原配置顺序列出，仅用于查阅，不代表执行顺序；不会按数组相邻位置补连边。',
    '- 实线依据节点类型记录下一节点或条件分支；结束节点没有前向出边，条件网关不使用 nextNodeId。其他已记录字段仍列于节点配置。',
    '- 条件网关按优先级从小到大匹配，首个满足条件的分支生效，否则走默认分支。本文保留分支配置顺序，不执行表达式。',
    '- 虚线仅表示显式配置的允许退回目标，不是普通后继。未填写或空退回列表时，运行时按祖先节点规则确定，不能解释为禁止退回。',
    '- 并行会签是多人审批节点，不表示并行分支；角色代码仅展示记录值，不用于推断负责人。',
    '- 图中保留已记录的分支和回路，不递归展开；未知引用目标标为“未找到节点”。',
    '',
    '## 流程图',
    '',
    ...mermaidDiagram(workflow),
    '',
    '## 节点配置',
    '',
  ];

  if (nodesById.size !== workflow.nodes.length) {
    lines.push('注意：存在重复节点 ID；引用按最后一个同 ID 节点定位，请核对原始配置。', '');
  }
  if (workflow.nodes.length === 0) lines.push('未记录节点。', '');

  for (const node of workflow.nodes) {
    const assignees = node.assigneeIds?.some((memberId) => memberId.trim() !== '')
      ? node.assigneeIds.map((memberId) => {
        if (memberId.trim() === '') return missingValue;
        const member = membersById.get(memberId);
        return `${member ? markdownText(member.name) : '未知成员'}（ID：${markdownText(memberId)}）`;
      }).join('<br>')
      : missingValue;
    const returns = node.allowReturnToNodeIds?.length
      ? node.allowReturnToNodeIds.map(nodeReference).join('<br>')
      : '未填写（运行时按祖先节点规则确定）';
    const policy = node.countersignPolicy === 'unanimous'
      ? '全员通过（unanimous）'
      : node.countersignPolicy === 'ratio'
        ? '按比例通过（ratio）'
        : markdownText(node.countersignPolicy);

    lines.push(
      `### ${markdownText(node.name)}`,
      '',
      '| 配置项 | 已记录内容 |',
      '| --- | --- |',
      `| 原始节点 ID | ${markdownText(node.id)} |`,
      `| 节点名称 | ${markdownText(node.name)} |`,
      `| 节点类型 | ${nodeKindLabels[node.kind] ?? '未知类型'}（${markdownText(node.kind)}） |`,
      `| 负责人（assigneeIds） | ${assignees} |`,
      `| 角色代码（roleCode） | ${markdownText(node.roleCode)} |`,
      `| 会签策略（countersignPolicy） | ${policy} |`,
      `| 通过比例（passRatio） | ${markdownText(node.passRatio)} |`,
      `| 时限（slaHours，小时） | ${markdownText(node.slaHours)} |`,
      `| 自动跳过条件（autoSkipExpr） | ${markdownText(node.autoSkipExpr)} |`,
      `| 下一节点（nextNodeId） | ${nodeReference(node.nextNodeId)} |`,
      `| 默认下一节点（defaultNextNodeId） | ${nodeReference(node.defaultNextNodeId)} |`,
      `| 允许退回节点（allowReturnToNodeIds） | ${returns} |`,
      '',
      '#### 条件分支配置（branches）',
      '',
    );
    if (node.branches?.length) {
      lines.push('| 分支 ID | 名称 | 条件表达式 | 优先级 | 目标节点 |', '| --- | --- | --- | --- | --- |');
      for (const branch of node.branches) {
        lines.push(`| ${markdownText(branch.id)} | ${markdownText(branch.label)} | ${markdownText(branch.expression)} | ${markdownText(branch.priority)} | ${nodeReference(branch.targetNodeId)} |`);
      }
    } else {
      lines.push('未填写。');
    }
    lines.push('');
  }

  return `${lines.join('\n').trimEnd()}\n`;
}

export function workflowHandoffFilename(workflow: WorkflowDefinition): string {
  const cleanedName = workflow.name.normalize('NFC')
    .replace(/[<>:"/\\|?*\u0000-\u001f\u007f\u2028\u2029\u202a-\u202e\u2066-\u2069]/g, '_')
    .trim()
    .replace(/^[. ]+|[. ]+$/g, '');
  const shortenedName = Array.from(cleanedName).slice(0, 50).join('').replace(/[. ]+$/g, '');
  const safeName = shortenedName || '流程';
  const deviceSafeName = /^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)/i.test(safeName)
    ? `_${safeName}`
    : safeName;
  return `${deviceSafeName}-交接文档.md`;
}
