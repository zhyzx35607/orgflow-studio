import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { App } from './App';
import { defaultGateway } from './services/gateway';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

it('edits a DAG and schema, debugs a formula, compiles a policy and replays a simulation without an API', async () => {
  const network = vi.fn().mockRejectedValue(new Error('API unavailable'));
  vi.stubGlobal('fetch', network);
  const { schemas } = await defaultGateway.getWorkspaceSnapshot('ws_nebula');
  const [initial] = schemas;
  await defaultGateway.saveFormSchema('ws_nebula', { ...initial, title: 'Offline revision' });
  render(<App />);

  const sandbox = await screen.findByRole('region', { name: 'AST formula sandbox' });
  fireEvent.change(within(sandbox).getByRole('textbox'), { target: { value: '1 + 2 * 3' } });
  const trace = JSON.parse(sandbox.querySelector('pre')!.textContent!);
  expect(trace.result).toBe(7);
  expect(trace.tokens.length).toBeGreaterThan(0);
  expect(trace.ast).toBeDefined();
  expect(trace.steps.length).toBeGreaterThan(1);

  fireEvent.click(screen.getByRole('button', { name: '查看历史版本' }));
  await waitFor(() => expect(screen.getByLabelText('Schema diff').textContent).toContain('Offline revision'));
  fireEvent.click(screen.getByRole('button', { name: '回滚到 v1' }));
  await waitFor(async () => {
    const { schemas: restored } = await defaultGateway.getWorkspaceSnapshot('ws_nebula');
    expect(restored[0]).toMatchObject({ title: initial.title, version: 3 });
  });

  fireEvent.click(screen.getByRole('button', { name: /多级会签与工单流转/ }));
  fireEvent.click(screen.getByRole('button', { name: '打开 DAG 流程设计器' }));
  const designer = within(screen.getByRole('region', { name: 'Workflow DAG designer' }));
  const diagram = designer.getByRole('img');
  expect(diagram.querySelector('path[marker-end]')?.getAttribute('d')).toContain(' C ');
  fireEvent.click(designer.getByRole('button', { name: '添加 serial_approval' }));
  expect(designer.getByRole('alert').textContent).toMatch(/approval requires distinct assignees/i);
  fireEvent.change(designer.getByLabelText('名称'), { target: { value: 'Offline review' } });
  expect(within(diagram).getByText('Offline review')).toBeTruthy();
  fireEvent.click(designer.getByRole('button', { name: '删除节点' }));
  expect(designer.queryByRole('alert')).toBeNull();

  fireEvent.click(within(diagram).getByText('采购总金额条件路由网关'));
  fireEvent.click(designer.getByRole('button', { name: '添加条件分支' }));
  const branch = within(designer.getByRole('group', { name: '新条件' }));
  fireEvent.change(branch.getByLabelText('分支目标'), { target: { value: 'node_end' } });
  fireEvent.change(branch.getByLabelText('条件表达式'), { target: { value: 'grandTotal < 0' } });
  expect(designer.queryByRole('alert')).toBeNull();

  fireEvent.click(screen.getByText('50 角色仿真回放'));
  fireEvent.click(screen.getByRole('button', { name: '下一事件' }));
  expect(screen.getByText('member_2 · submit')).toBeTruthy();

  fireEvent.change(screen.getByLabelText('仿真流程'), { target: { value: '1' } });
  expect(screen.queryByText('member_2 · submit')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '下一事件' }));
  const resetReplay = screen.getByRole('button', { name: '重新播放' });
  fireEvent.click(resetReplay);
  expect((resetReplay as HTMLButtonElement).disabled).toBe(true);

  fireEvent.click(screen.getByRole('button', { name: '保存已验证流程' }));
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Workflow DAG designer' })).toBeNull());

  const saved = await defaultGateway.getWorkspaceSnapshot('ws_nebula');
  const gateway = saved.workflows.flatMap((workflow) => workflow.nodes).find((node) => node.id === 'node_amount_gateway');
  expect(gateway?.branches).toContainEqual(expect.objectContaining({
    expression: 'grandTotal < 0', targetNodeId: 'node_end',
  }));

  fireEvent.click(screen.getByRole('button', { name: '制度一键编译' }));
  fireEvent.click(screen.getByRole('button', { name: '编译并运行八条边界工单' }));
  await screen.findByText('静态检查、公式依赖图、流程 DAG 与边界试跑通过。');
  fireEvent.click(screen.getByRole('button', { name: '发布为本地 Schema 与流程' }));
  await waitFor(async () => {
    const published = await defaultGateway.getWorkspaceSnapshot('ws_nebula');
    expect(published.workflows.some((workflow) => workflow.id === 'wf_policy_draft')).toBe(true);
  });
  expect(network.mock.calls.every(([url]) => String(url).endsWith('/health'))).toBe(true);
}, 20000);
