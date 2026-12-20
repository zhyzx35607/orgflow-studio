import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  filterRepositories,
  GitHubRepository,
  loadOrganizationRepositories,
  serializeRepositoriesCsv,
} from './orgRepoInventory';

function makeRepository(id: number, changes: Partial<GitHubRepository> = {}): GitHubRepository {
  return {
    id,
    name: `repository-${id}`,
    full_name: `example-org/repository-${id}`,
    description: '团队协作仓库',
    language: 'TypeScript',
    stargazers_count: 12,
    forks_count: 3,
    default_branch: 'main',
    private: false,
    archived: false,
    disabled: false,
    fork: false,
    pushed_at: '2026-12-19T10:30:00Z',
    html_url: `https://github.com/example-org/repository-${id}`,
    ...changes,
  };
}

function jsonResponse(value: unknown, status = 200, link?: string): Response {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      'Content-Type': 'application/json',
      ...(link ? { Link: link } : {}),
    },
  });
}

afterEach(() => vi.unstubAllGlobals());

describe('loadOrganizationRepositories', () => {
  it('loads every public repository page and deduplicates repositories by their stable ID', async () => {
    const firstPage = Array.from({ length: 100 }, (_, index) => makeRepository(index + 1));
    const updatedRepository = makeRepository(100, { description: '更新后的描述' });
    const finalRepository = makeRepository(101);
    const fetchMock = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse(
        firstPage,
        200,
        '<https://api.github.com/orgs/example-org/repos?type=public&per_page=100&sort=full_name&direction=asc&page=2>; rel="next"',
      ))
      .mockResolvedValueOnce(jsonResponse([updatedRepository, finalRepository]));
    vi.stubGlobal('fetch', fetchMock);
    const controller = new AbortController();

    const repositories = await loadOrganizationRepositories(' example-org ', controller.signal);

    expect(repositories).toEqual([...firstPage.slice(0, 99), updatedRepository, finalRepository]);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    for (const [index, call] of fetchMock.mock.calls.entries()) {
      const url = new URL(String(call[0]));
      expect(url.origin).toBe('https://api.github.com');
      expect(url.pathname).toBe('/orgs/example-org/repos');
      expect(Object.fromEntries(url.searchParams)).toEqual({
        type: 'public', per_page: '100', sort: 'full_name', direction: 'asc', page: String(index + 1),
      });
      expect(call[1]).toEqual({
        headers: { Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' },
        credentials: 'omit',
        signal: controller.signal,
      });
    }
  });

  it('follows GitHub pagination links and stops after an exact full page with no next link', async () => {
    const fullPage = Array.from({ length: 100 }, (_, index) => makeRepository(index + 1));
    const fetchMock = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse(
        fullPage,
        200,
        '<https://api.github.com/orgs/example-org/repos?type=public&page=2>; rel="next", <https://api.github.com/orgs/example-org/repos?type=public&page=1>; rel="prev"',
      ))
      .mockResolvedValueOnce(jsonResponse(fullPage))
      .mockResolvedValueOnce(jsonResponse([]));
    vi.stubGlobal('fetch', fetchMock);

    await expect(loadOrganizationRepositories('example-org')).resolves.toEqual(fullPage);
    await expect(loadOrganizationRepositories('empty-org')).resolves.toEqual([]);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(new URL(String(fetchMock.mock.calls[1][0])).searchParams.get('page')).toBe('2');
  });

  it('rejects blank organization names before requesting GitHub', async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal('fetch', fetchMock);

    await expect(loadOrganizationRepositories('  ')).rejects.toThrow('请输入 GitHub 组织名称。');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    [404, '未找到该 GitHub 组织，请检查组织名称。'],
    [403, 'GitHub API 访问受限，请稍后重试。'],
    [429, 'GitHub API 访问受限，请稍后重试。'],
    [503, 'GitHub 服务暂时不可用，请稍后重试。'],
    [422, '加载仓库失败（GitHub 422），请稍后重试。'],
  ])('localizes GitHub HTTP %s errors', async (status, message) => {
    vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({}, status)));

    await expect(loadOrganizationRepositories('example-org')).rejects.toThrow(message);
  });

  it('rejects a later-page failure without returning an incomplete inventory', async () => {
    const firstPage = Array.from({ length: 100 }, (_, index) => makeRepository(index + 1));
    vi.stubGlobal('fetch', vi.fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse(
        firstPage,
        200,
        '<https://api.github.com/orgs/example-org/repos?page=2>; rel="next"',
      ))
      .mockResolvedValueOnce(jsonResponse({}, 403)));

    await expect(loadOrganizationRepositories('example-org')).rejects.toThrow('GitHub API 访问受限');
  });

  it('localizes network and invalid response errors', async () => {
    const fetchMock = vi.fn<typeof fetch>()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(new Response('invalid JSON'))
      .mockResolvedValueOnce(jsonResponse({ message: 'unexpected object' }));
    vi.stubGlobal('fetch', fetchMock);

    await expect(loadOrganizationRepositories('example-org')).rejects.toThrow('无法连接 GitHub，请检查网络后重试。');
    await expect(loadOrganizationRepositories('example-org')).rejects.toThrow('GitHub 返回的仓库数据无法读取，请稍后重试。');
    await expect(loadOrganizationRepositories('example-org')).rejects.toThrow('GitHub 返回的仓库数据格式无效。');
  });

  it('preserves cancellation errors for callers', async () => {
    const abortError = new DOMException('The operation was aborted.', 'AbortError');
    vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockRejectedValue(abortError));

    await expect(loadOrganizationRepositories('example-org')).rejects.toBe(abortError);
  });
});

describe('filterRepositories', () => {
  const repositories = [
    makeRepository(1, { name: 'Alpha', description: '中文协作🙂' }),
    makeRepository(2, { name: 'Archived-alpha', archived: true }),
    makeRepository(3, { name: 'python-alpha', language: 'Python' }),
    makeRepository(4, { name: 'missing-language', language: null, description: null }),
  ];

  it('combines case-insensitive search, language, and archive filters without mutating its input', () => {
    expect(filterRepositories(repositories, { query: ' ALPHA ', language: 'TypeScript', status: 'active' }))
      .toEqual([repositories[0]]);
    expect(filterRepositories(repositories, { query: 'alpha', status: 'archived' }))
      .toEqual([repositories[1]]);
    expect(filterRepositories(repositories, { query: '中文协作🙂' })).toEqual([repositories[0]]);
    expect(filterRepositories(repositories, { query: 'EXAMPLE-ORG/' })).toEqual(repositories);
    expect(filterRepositories(repositories, { query: '', language: '', status: 'all' })).toEqual(repositories);
    expect(repositories).toHaveLength(4);
  });

  it('returns an empty result when no repositories match', () => {
    expect(filterRepositories(repositories, { query: 'no match' })).toEqual([]);
    expect(filterRepositories([], { status: 'active' })).toEqual([]);
  });
});

describe('serializeRepositoriesCsv', () => {
  const csvHeader = '"组织","仓库标识","仓库名称","完整名称","描述","主要语言","星标数","分叉数","默认分支","可见性","归档状态","禁用状态","是否分叉","最近推送时间","仓库链接"';

  it('exports exactly the supplied rows with Chinese headers, UTF-8 BOM, and lossless CSV quoting', () => {
    const repositories = [
      makeRepository(1, {
        name: '=SUM(A1:A2)',
        description: '中文🙂, first line\r\nsecond "line"',
        language: null,
        default_branch: 'feature,"quoted"',
        archived: true,
        disabled: true,
        fork: true,
        pushed_at: null,
      }),
      makeRepository(2, { description: null, private: true }),
    ];

    expect(serializeRepositoriesCsv(' example-org ', repositories)).toBe([
      `\uFEFF${csvHeader}`,
      '"example-org","1","\'=SUM(A1:A2)","example-org/repository-1","中文🙂, first line\r\nsecond ""line""","","12","3","feature,""quoted""","公开","已归档","是","是","","https://github.com/example-org/repository-1"',
      '"example-org","2","repository-2","example-org/repository-2","","TypeScript","12","3","main","私有","活跃","否","否","2026-12-19T10:30:00Z","https://github.com/example-org/repository-2"',
    ].join('\r\n'));
  });

  it('exports headers for an empty result and keeps formula-like strings inert', () => {
    expect(serializeRepositoriesCsv('example-org', [])).toBe(`\uFEFF${csvHeader}`);
    const repository = makeRepository(1, {
      description: '\t@SUM(A1:A2)',
      default_branch: '-formula',
      language: '+formula',
    });
    const csv = serializeRepositoriesCsv('=organization', [repository]);

    expect(csv).toContain('"\'=organization"');
    expect(csv).toContain('"\'\t@SUM(A1:A2)"');
    expect(csv).toContain('"\'-formula"');
    expect(csv).toContain('"\'+formula"');
  });
});
