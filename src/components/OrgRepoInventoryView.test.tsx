import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { GitHubRepository } from '../utils/orgRepoInventory';
import { OrgRepoInventoryView } from './OrgRepoInventoryView';

const originalCreateObjectURL = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
const originalRevokeObjectURL = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL');
const createObjectURL = vi.fn((_blob: Blob) => 'blob:organization-repositories');
const revokeObjectURL = vi.fn();
let downloadedLink: HTMLAnchorElement | undefined;

function makeRepository(id: number, name: string, changes: Partial<GitHubRepository> = {}): GitHubRepository {
  return {
    id,
    name,
    full_name: `example-org/${name}`,
    description: 'Organization repository',
    language: 'TypeScript',
    stargazers_count: 7,
    forks_count: 2,
    default_branch: 'main',
    private: false,
    archived: false,
    disabled: false,
    fork: false,
    pushed_at: '2026-12-17T09:30:00Z',
    html_url: `https://github.com/example-org/${name}`,
    ...changes,
  };
}

const repositories = [
  makeRepository(101, 'client-target', { description: 'Client, with "quoted" details\nand a second line' }),
  makeRepository(102, 'client-archive', { archived: true }),
  makeRepository(103, 'client-python', { language: 'Python' }),
  makeRepository(104, 'server-tools'),
];

function readBlob(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
}

async function loadRepositories(): Promise<void> {
  fireEvent.change(screen.getByRole('textbox', { name: 'GitHub 组织名' }), {
    target: { value: 'example-org' },
  });
  fireEvent.click(screen.getByRole('button', { name: '加载仓库' }));
  await screen.findByRole('link', { name: 'example-org/client-target' });
}

beforeEach(() => {
  createObjectURL.mockClear();
  revokeObjectURL.mockClear();
  downloadedLink = undefined;
  Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createObjectURL });
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revokeObjectURL });
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    downloadedLink = this;
  });
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(repositories), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  if (originalCreateObjectURL) Object.defineProperty(URL, 'createObjectURL', originalCreateObjectURL);
  else Reflect.deleteProperty(URL, 'createObjectURL');
  if (originalRevokeObjectURL) Object.defineProperty(URL, 'revokeObjectURL', originalRevokeObjectURL);
  else Reflect.deleteProperty(URL, 'revokeObjectURL');
});

it('loads GitHub repositories and downloads only the currently filtered table results', async () => {
  render(<OrgRepoInventoryView />);
  await loadRepositories();
  const table = within(screen.getByRole('table', { name: '组织仓库清单' }));
  expect(table.getAllByRole('row')).toHaveLength(repositories.length + 1);

  fireEvent.change(screen.getByRole('searchbox', { name: '搜索仓库' }), { target: { value: 'CLIENT' } });
  fireEvent.change(screen.getByRole('combobox', { name: '语言' }), { target: { value: 'TypeScript' } });
  fireEvent.change(screen.getByRole('combobox', { name: '状态' }), { target: { value: 'active' } });
  expect(table.getAllByRole('row')).toHaveLength(2);
  expect(table.getByRole('link', { name: 'example-org/client-target' }).getAttribute('href'))
    .toBe('https://github.com/example-org/client-target');

  fireEvent.click(screen.getByRole('button', { name: '导出 CSV' }));

  expect(createObjectURL).toHaveBeenCalledOnce();
  const blob = createObjectURL.mock.calls[0][0];
  expect(blob).toBeInstanceOf(Blob);
  expect(blob.type).toMatch(/^text\/csv(?:;|$)/);
  expect(downloadedLink?.download).toBe('orgflow-example-org-repositories.csv');
  expect(downloadedLink?.href).toBe('blob:organization-repositories');
  expect(downloadedLink?.isConnected).toBe(false);
  const csv = await readBlob(blob);
  expect(csv).toContain('example-org/client-target');
  expect(csv).toContain('"Client, with ""quoted"" details\nand a second line"');
  for (const repository of repositories.slice(1)) expect(csv).not.toContain(repository.full_name);
  await screen.findByText('已导出 1 个仓库。');
  await waitFor(() => expect(revokeObjectURL).toHaveBeenCalledWith('blob:organization-repositories'));
});

it('disables export when the current filters have no matching repositories', async () => {
  render(<OrgRepoInventoryView />);
  await loadRepositories();
  fireEvent.change(screen.getByRole('searchbox', { name: '搜索仓库' }), {
    target: { value: 'a-repository-that-does-not-exist' },
  });

  expect(screen.getByText('没有符合筛选条件的仓库。')).toBeTruthy();
  const exportButton = screen.getByRole<HTMLButtonElement>('button', { name: '导出 CSV' });
  expect(exportButton.disabled).toBe(true);
  fireEvent.click(exportButton);
  expect(createObjectURL).not.toHaveBeenCalled();
  expect(downloadedLink).toBeUndefined();
});

it('shows a Chinese load error and keeps export disabled after GitHub rejects a request', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ message: 'Not Found' }), {
    status: 404,
    headers: { 'Content-Type': 'application/json' },
  })));
  render(<OrgRepoInventoryView />);
  fireEvent.click(screen.getByRole('button', { name: '加载仓库' }));

  const alert = await screen.findByRole('alert');
  expect(alert.textContent).toMatch(/^加载仓库失败：/);
  expect(alert.textContent).toMatch(/[\u4e00-\u9fff]/);
  const exportButton = screen.queryByRole<HTMLButtonElement>('button', { name: '导出 CSV' });
  expect(exportButton === null || exportButton.disabled).toBe(true);
  expect(createObjectURL).not.toHaveBeenCalled();
});
