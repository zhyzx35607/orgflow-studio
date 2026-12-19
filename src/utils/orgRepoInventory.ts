import { escapeCsvCell } from './csv';

export interface GitHubRepository {
  id: number;
  name: string;
  full_name: string;
  description: string | null;
  language: string | null;
  stargazers_count: number;
  forks_count: number;
  default_branch: string;
  private: boolean;
  archived: boolean;
  disabled: boolean;
  fork: boolean;
  pushed_at: string | null;
  html_url: string;
}

export interface RepositoryFilters {
  query?: string;
  language?: string;
  status?: 'all' | 'active' | 'archived';
}

function responseError(status: number): Error {
  if (status === 404) return new Error('未找到该 GitHub 组织，请检查组织名称。');
  if (status === 403 || status === 429) return new Error('GitHub API 访问受限，请稍后重试。');
  if (status >= 500) return new Error('GitHub 服务暂时不可用，请稍后重试。');
  return new Error(`加载仓库失败（GitHub ${status}），请稍后重试。`);
}

function isAbortError(error: unknown): boolean {
  return typeof error === 'object'
    && error !== null
    && 'name' in error
    && error.name === 'AbortError';
}

function nextPageUrl(linkHeader: string | null): string | null {
  if (!linkHeader) return null;

  const nextLink = linkHeader.split(',').find((link) => {
    const relation = link.match(/;\s*rel="?([^";]+)"?/);
    return relation?.[1].split(/\s+/).includes('next') ?? false;
  });
  const url = nextLink?.match(/^\s*<([^>]+)>/)?.[1];
  return url ?? null;
}

export async function loadOrganizationRepositories(
  organization: string,
  signal?: AbortSignal,
): Promise<GitHubRepository[]> {
  const organizationName = organization.trim();
  if (!organizationName) throw new Error('请输入 GitHub 组织名称。');

  const repositories = new Map<number, GitHubRepository>();
  const initialUrl = new URL(`https://api.github.com/orgs/${encodeURIComponent(organizationName)}/repos`);
  initialUrl.search = new URLSearchParams({
    type: 'public',
    per_page: '100',
    sort: 'full_name',
    direction: 'asc',
    page: '1',
  }).toString();
  let nextUrl: string | null = null;
  while (true) {
    const url = nextUrl ?? initialUrl.toString();

    let response: Response;
    try {
      response = await fetch(url, {
        headers: {
          Accept: 'application/vnd.github+json',
          'X-GitHub-Api-Version': '2022-11-28',
        },
        credentials: 'omit',
        signal,
      });
    } catch (error) {
      if (signal?.aborted || isAbortError(error)) throw error;
      throw new Error('无法连接 GitHub，请检查网络后重试。');
    }
    if (!response.ok) throw responseError(response.status);

    let pageRepositories: GitHubRepository[];
    try {
      pageRepositories = await response.json() as GitHubRepository[];
    } catch (error) {
      if (signal?.aborted || isAbortError(error)) throw error;
      throw new Error('GitHub 返回的仓库数据无法读取，请稍后重试。');
    }
    if (!Array.isArray(pageRepositories)) throw new Error('GitHub 返回的仓库数据格式无效。');

    for (const repository of pageRepositories) repositories.set(repository.id, repository);
    nextUrl = nextPageUrl(response.headers.get('Link'));
    if (!nextUrl) return [...repositories.values()];
  }
}

export function filterRepositories(
  repositories: GitHubRepository[],
  filters: RepositoryFilters,
): GitHubRepository[] {
  const query = filters.query?.trim().toLowerCase();
  return repositories.filter((repository) => {
    const searchableText = [repository.name, repository.full_name, repository.description ?? '']
      .join(' ')
      .toLowerCase();
    return (!query || searchableText.includes(query))
      && (!filters.language || repository.language === filters.language)
      && (filters.status !== 'active' || !repository.archived)
      && (filters.status !== 'archived' || repository.archived);
  });
}

export function serializeRepositoriesCsv(
  organization: string,
  repositories: GitHubRepository[],
): string {
  const rows = [
    ['组织', '仓库标识', '仓库名称', '完整名称', '描述', '主要语言', '星标数', '分叉数', '默认分支', '可见性', '归档状态', '禁用状态', '是否分叉', '最近推送时间', '仓库链接'],
    ...repositories.map((repository) => [
      organization.trim(),
      repository.id,
      repository.name,
      repository.full_name,
      repository.description ?? '',
      repository.language ?? '',
      repository.stargazers_count,
      repository.forks_count,
      repository.default_branch,
      repository.private ? '私有' : '公开',
      repository.archived ? '已归档' : '活跃',
      repository.disabled ? '是' : '否',
      repository.fork ? '是' : '否',
      repository.pushed_at ?? '',
      repository.html_url,
    ]),
  ];
  return `\uFEFF${rows.map((row) => row.map(escapeCsvCell).join(',')).join('\r\n')}`;
}
