import { describe, expect, it } from 'vitest';
import type { WorkflowDefinition, WorkflowNode, WorkspaceMember } from '../types/domain';
import { exportWorkflowHandoffMarkdown, workflowHandoffFilename } from './workflowHandoff';

const member: WorkspaceMember = {
  id: 'member-1',
  workspaceId: 'workspace-1',
  departmentId: 'department-1',
  name: '张审批',
  title: '财务主管',
  email: 'reviewer@example.test',
  roleIds: ['finance'],
};

function makeWorkflow(nodes: WorkflowNode[] = []): WorkflowDefinition {
  return {
    id: 'workflow-1',
    workspaceId: member.workspaceId,
    formSchemaId: 'form-1',
    name: '采购审批',
    description: '采购申请的审批与复核',
    version: 7,
    nodes,
  };
}

function diagram(markdown: string): string {
  return markdown.split('```mermaid\n')[1].split('\n```')[0];
}

function nodeSection(markdown: string, name: string): string {
  return markdown.split(`### ${name}\n`)[1].split('\n### ')[0];
}

describe('exportWorkflowHandoffMarkdown', () => {
  it('exports configured Chinese branches, defaults, forward cycles and explicit returns without connecting array neighbours', () => {
    const workflow = makeWorkflow([
      { id: 'end', name: '结束', kind: 'end' },
      { id: 'review', name: '部门审批', kind: 'serial_approval', nextNodeId: 'gate', allowReturnToNodeIds: ['start'] },
      { id: 'start', name: '发起', kind: 'start', nextNodeId: 'review' },
      {
        id: 'gate', name: '金额判断', kind: 'condition_gateway', defaultNextNodeId: 'end',
        branches: [
          { id: 'high', label: '大额采购', expression: 'amount > 1000', priority: 20, targetNodeId: 'finance' },
          { id: 'retry', label: '重新审批', expression: 'needsReview == true', priority: 1, targetNodeId: 'review' },
        ],
      },
      { id: 'finance', name: '财务会签', kind: 'parallel_countersign', nextNodeId: 'gate', allowReturnToNodeIds: ['review', 'start'] },
      { id: 'isolated', name: '独立节点', kind: 'serial_approval' },
    ]);

    const markdown = exportWorkflowHandoffMarkdown(workflow, []);
    const graph = diagram(markdown);
    const edges = graph.split('\n').filter((line) => line.includes(' -->') || line.includes(' -.->'));

    expect(markdown.startsWith('# 采购审批交接文档\n')).toBe(true);
    expect(graph).toContain('node_2(["发起<br/>ID：start"])');
    expect(graph).toContain('node_3{"金额判断<br/>ID：gate"}');
    expect(edges).toEqual([
      '  node_1 --> node_3',
      '  node_1 -.->|"允许退回（配置）"| node_2',
      '  node_2 --> node_1',
      '  node_3 -->|"分支：大额采购；条件：amount #62; 1000；优先级：20；ID：high"| node_4',
      '  node_3 -->|"分支：重新审批；条件：needsReview == true；优先级：1；ID：retry"| node_1',
      '  node_3 -->|"默认分支"| node_0',
      '  node_4 --> node_3',
      '  node_4 -.->|"允许退回（配置）"| node_1',
      '  node_4 -.->|"允许退回（配置）"| node_2',
    ]);
    expect(graph).not.toContain('node_0 --> node_1');
    expect(graph).not.toMatch(/node_5 (?:-->|-\.->)/);
    expect(markdown).toContain('不代表执行顺序');
    expect(markdown).toContain('并行会签是多人审批节点，不表示并行分支');
    expect(markdown.indexOf('| high |')).toBeLessThan(markdown.indexOf('| retry |'));
  });

  it('records every existing workflow and node field without inventing operation descriptions or defaults', () => {
    const workflow = makeWorkflow([
      {
        id: 'review', name: '财务复核', kind: 'parallel_countersign', assigneeIds: [member.id],
        roleCode: 'finance', countersignPolicy: 'ratio', passRatio: 0.75, slaHours: 0,
        autoSkipExpr: 'amount == 0', nextNodeId: 'end', defaultNextNodeId: 'end',
        allowReturnToNodeIds: ['start'],
        branches: [{ id: 'stored', label: '已记录分支', expression: 'amount < 5', priority: 0, targetNodeId: 'end' }],
      },
      { id: 'start', name: '提交', kind: 'start', nextNodeId: 'review' },
      { id: 'end', name: '归档', kind: 'end' },
    ]);

    const markdown = exportWorkflowHandoffMarkdown(workflow, [member]);
    const section = nodeSection(markdown, '财务复核');

    expect(markdown).toContain('| 流程 ID | workflow-1 |');
    expect(markdown).toContain('| 工作区 ID | workspace-1 |');
    expect(markdown).toContain('| 表单 ID | form-1 |');
    expect(markdown).toContain('| 版本 | 7 |');
    expect(markdown).toContain('| 流程说明 | 采购申请的审批与复核 |');
    expect(section).toContain('| 原始节点 ID | review |');
    expect(section).toContain('| 负责人（assigneeIds） | 张审批（ID：member-1） |');
    expect(section).toContain('| 角色代码（roleCode） | finance |');
    expect(section).toContain('| 会签策略（countersignPolicy） | 按比例通过（ratio） |');
    expect(section).toContain('| 通过比例（passRatio） | 0.75 |');
    expect(section).toContain('| 时限（slaHours，小时） | 0 |');
    expect(section).toContain('| 自动跳过条件（autoSkipExpr） | amount == 0 |');
    expect(section).toContain('| 下一节点（nextNodeId） | 归档（ID：end） |');
    expect(section).toContain('| 默认下一节点（defaultNextNodeId） | 归档（ID：end） |');
    expect(section).toContain('| 允许退回节点（allowReturnToNodeIds） | 提交（ID：start） |');
    expect(section).toContain('| stored | 已记录分支 | amount &#60; 5 | 0 | 归档（ID：end） |');
    expect(nodeSection(markdown, '提交')).toContain('| 会签策略（countersignPolicy） | 未填写 |');
    expect(markdown).not.toContain('财务主管');
    expect(markdown).not.toContain(member.email);
    expect(markdown).not.toContain('操作步骤：');
  });

  it('uses only recorded assignees in the same workspace and preserves unknown IDs', () => {
    const workflow = makeWorkflow([
      { id: 'first', name: '无负责人', kind: 'serial_approval', roleCode: 'finance' },
      { id: 'second', name: '空负责人', kind: 'serial_approval', assigneeIds: [] },
      { id: 'third', name: '已配置负责人', kind: 'serial_approval', assigneeIds: ['member-1', 'unknown', 'other-workspace'] },
      { id: 'fourth', name: '空白负责人', kind: 'serial_approval', assigneeIds: ['', '  '] },
      { id: 'fifth', name: '混合空白负责人', kind: 'serial_approval', assigneeIds: ['  ', 'member-1'] },
    ]);
    const members = [
      member,
      { ...member, id: 'other-workspace', workspaceId: 'workspace-2', name: '不能匹配的成员' },
      { ...member, workspaceId: 'workspace-2', name: '不能覆盖的同 ID 成员' },
    ];

    const markdown = exportWorkflowHandoffMarkdown(workflow, members);

    expect(nodeSection(markdown, '无负责人')).toContain('| 负责人（assigneeIds） | 未填写 |');
    expect(nodeSection(markdown, '空负责人')).toContain('| 负责人（assigneeIds） | 未填写 |');
    expect(nodeSection(markdown, '空白负责人')).toContain('| 负责人（assigneeIds） | 未填写 |');
    expect(nodeSection(markdown, '混合空白负责人')).toContain('| 负责人（assigneeIds） | 未填写<br>张审批（ID：member-1） |');
    expect(nodeSection(markdown, '已配置负责人')).toContain('张审批（ID：member-1）<br>未知成员（ID：unknown）<br>未知成员（ID：other-workspace）');
    expect(markdown).not.toContain('不能匹配的成员');
    expect(markdown).not.toContain('不能覆盖的同 ID 成员');
    expect(nodeSection(markdown, '无负责人')).not.toContain(member.name);
  });

  it('does not interpret missing or empty return configuration as a ban or infer any return edges', () => {
    const workflow = makeWorkflow([
      { id: 'start', name: '发起', kind: 'start', nextNodeId: 'review' },
      { id: 'review', name: '审批', kind: 'serial_approval', nextNodeId: 'end', allowReturnToNodeIds: [] },
      { id: 'end', name: '完成', kind: 'end' },
    ]);

    const markdown = exportWorkflowHandoffMarkdown(workflow, []);

    expect(nodeSection(markdown, '发起')).toContain('未填写（运行时按祖先节点规则确定）');
    expect(nodeSection(markdown, '审批')).toContain('未填写（运行时按祖先节点规则确定）');
    expect(diagram(markdown)).not.toContain('-.->');
    expect(markdown).not.toContain('禁止退回 |');
  });

  it('preserves missing target references and self loops without expanding them', () => {
    const workflow = makeWorkflow([
      { id: 'loop', name: '循环节点', kind: 'serial_approval', nextNodeId: 'loop', allowReturnToNodeIds: ['missing'] },
      { id: 'orphan', name: '缺失后继', kind: 'start', nextNodeId: 'missing' },
    ]);

    const markdown = exportWorkflowHandoffMarkdown(workflow, []);
    const graph = diagram(markdown);

    expect(graph).toContain('node_0 --> node_0');
    expect(graph).toContain('missing_0["未找到节点<br/>ID：missing"]');
    expect(graph).toContain('node_0 -.->|"允许退回（配置）"| missing_0');
    expect(graph).toContain('node_1 --> missing_0');
    expect(graph.match(/missing_0\[/g)).toHaveLength(1);
    expect(markdown).toContain('missing（未找到节点）');
  });

  it('uses outgoing node semantics while retaining incompatible stored fields only in the configuration', () => {
    const workflow = makeWorkflow([
      {
        id: 'review', name: '审批', kind: 'serial_approval', nextNodeId: 'gate', defaultNextNodeId: 'unused',
        branches: [{ id: 'inactive', label: '非网关配置', expression: 'true', priority: 1, targetNodeId: 'unused' }],
      },
      {
        id: 'gate', name: '判断', kind: 'condition_gateway', nextNodeId: 'unused', defaultNextNodeId: 'end',
        branches: [{ id: 'active', label: '有效分支', expression: 'true', priority: 2, targetNodeId: 'review' }],
      },
      {
        id: 'end', name: '完成', kind: 'end', nextNodeId: 'unused', defaultNextNodeId: 'unused',
        branches: [{ id: 'ended', label: '结束节点配置', expression: 'true', priority: 3, targetNodeId: 'unused' }],
      },
    ]);

    const markdown = exportWorkflowHandoffMarkdown(workflow, []);
    const graph = diagram(markdown);

    expect(graph.split('\n').filter((line) => line.includes(' -->'))).toEqual([
      '  node_0 --> node_1',
      '  node_1 -->|"分支：有效分支；条件：true；优先级：2；ID：active"| node_0',
      '  node_1 -->|"默认分支"| node_2',
    ]);
    expect(graph).not.toContain('unused');
    expect(markdown).toContain('| inactive | 非网关配置 | true | 1 | unused（未找到节点） |');
    expect(markdown).toContain('| ended | 结束节点配置 | true | 3 | unused（未找到节点） |');
  });

  it('escapes malicious Markdown, Mermaid labels and HTML while retaining original text as safe entities', () => {
    const hostile = '危险"[]|<script>\\`\n```\nflowchart LR\nattacker-->injected\r\n& #entity;';
    const workflow = {
      ...makeWorkflow([
        {
          id: hostile, name: hostile, kind: 'condition_gateway', assigneeIds: [hostile],
          roleCode: hostile, autoSkipExpr: hostile, defaultNextNodeId: hostile,
          branches: [{ id: hostile, label: hostile, expression: hostile, targetNodeId: hostile, priority: 1 }],
        },
      ]),
      name: hostile, description: hostile, id: hostile, formSchemaId: hostile,
    };
    const markdown = exportWorkflowHandoffMarkdown(workflow, [{ ...member, id: hostile, name: hostile }]);
    const graph = diagram(markdown);

    expect(markdown.match(/^```/gm)).toHaveLength(2);
    expect(markdown).not.toContain('<script>');
    expect(markdown).not.toContain('\nattacker-->injected');
    expect(markdown).not.toContain('\nflowchart LR');
    expect(markdown).toContain('&#34;&#91;&#93;&#124;&#60;script&#62;&#92;&#96;<br>&#96;&#96;&#96;');
    expect(graph).toContain('#34;#91;#93;#124;#60;script#62;#92;#96;<br/>#96;#96;#96;');
    expect(graph).toContain('#38; #35;entity;');
    expect(graph.split('\n').filter((line) => / -->/.test(line))).toHaveLength(2);
    expect(graph).toContain('| node_0');
    expect(graph).not.toContain('attacker -->');
  });

  it('does not allow input br tags to bypass Markdown escaping', () => {
    const workflow = { ...makeWorkflow(), name: '<br>\n# 新标题', description: '<br><img src=x onerror=alert(1)>' };

    const markdown = exportWorkflowHandoffMarkdown(workflow, []);

    expect(markdown).toContain('&#60;br&#62;<br>&#35; 新标题');
    expect(markdown).not.toContain('<img');
    expect(markdown).not.toContain('\n# 新标题');
  });

  it('is deterministic and leaves workflow, branch ordering, returns and members unchanged', () => {
    const workflow = makeWorkflow([
      {
        id: 'gate', name: '判断', kind: 'condition_gateway', assigneeIds: [member.id], allowReturnToNodeIds: ['gate'],
        branches: [
          { id: 'later', label: '配置在前', expression: 'true', priority: 8, targetNodeId: 'gate' },
          { id: 'first', label: '配置在后', expression: 'false', priority: 0, targetNodeId: 'gate' },
        ],
      },
    ]);
    const members = [member];
    const original = JSON.stringify({ workflow, members });
    Object.freeze(workflow.nodes[0].branches?.[0]);
    Object.freeze(workflow.nodes[0].branches?.[1]);
    Object.freeze(workflow.nodes[0].branches);
    Object.freeze(workflow.nodes[0].assigneeIds);
    Object.freeze(workflow.nodes[0].allowReturnToNodeIds);
    Object.freeze(workflow.nodes[0]);
    Object.freeze(workflow.nodes);
    Object.freeze(workflow);
    Object.freeze(member);
    Object.freeze(members);

    const first = exportWorkflowHandoffMarkdown(workflow, members);
    const second = exportWorkflowHandoffMarkdown(workflow, members);

    expect(second).toBe(first);
    expect(JSON.stringify({ workflow, members })).toBe(original);
    expect(first).not.toMatch(/\d{4}-\d{2}-\d{2}T/);
  });
});

describe('workflowHandoffFilename', () => {
  it('keeps a readable Chinese name and Markdown extension', () => {
    expect(workflowHandoffFilename(makeWorkflow())).toBe('采购审批-交接文档.md');
  });

  it.each(['../采购/审批\\流程:*?"<>|\u0000\n. ', 'CON', 'nul.txt', ' . ', '', '😀'.repeat(100)])(
    'creates a safe bounded filename for %j', (name) => {
      const workflow = { ...makeWorkflow(), name };
      const filename = workflowHandoffFilename(workflow);

      expect(filename.endsWith('-交接文档.md')).toBe(true);
      expect(filename).not.toMatch(/[<>:"/\\|?*\u0000-\u001f\u007f]/);
      expect(filename).not.toMatch(/^[. ]|[. ]$/);
      expect(filename).not.toMatch(/^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)/i);
      expect(new TextEncoder().encode(filename).length).toBeLessThan(255);
      expect(workflowHandoffFilename(workflow)).toBe(filename);
      expect(workflow.name).toBe(name);
    },
  );

  it('uses a fallback for empty names and avoids splitting surrogate pairs', () => {
    expect(workflowHandoffFilename({ ...makeWorkflow(), name: ' . ' })).toBe('流程-交接文档.md');
    expect(workflowHandoffFilename({ ...makeWorkflow(), name: '😀'.repeat(100) })).toBe(`${'😀'.repeat(50)}-交接文档.md`);
  });
});
