import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { BookOpen, Download } from 'lucide-react';
import {
  filterRepositories,
  loadOrganizationRepositories,
  serializeRepositoriesCsv,
  type GitHubRepository,
  type RepositoryFilters,
} from '../utils/orgRepoInventory';
import './OrgRepoInventoryView.css';

type Inventory =
  | { phase: 'idle' | 'loading' }
  | { phase: 'error'; message: string }
  | { phase: 'loaded'; organization: string; repositories: GitHubRepository[] };

const initialFilters: RepositoryFilters = { query: '', language: '', status: 'all' };

export function OrgRepoInventoryView() {
  const [organization, setOrganization] = useState('octokit');
  const [inventory, setInventory] = useState<Inventory>({ phase: 'idle' });
  const [filters, setFilters] = useState(initialFilters);
  const [exportMessage, setExportMessage] = useState('');
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  const languages = useMemo(() => {
    if (inventory.phase !== 'loaded') return [];
    const options = new Set<string>();
    for (const repository of inventory.repositories) {
      if (repository.language) options.add(repository.language);
    }
    return [...options].sort((left, right) => left.localeCompare(right));
  }, [inventory]);

  const filteredRepos = useMemo(() => inventory.phase === 'loaded'
    ? filterRepositories(inventory.repositories, filters)
    : [], [inventory, filters]);

  const changeOrganization = (value: string) => {
    setOrganization(value);
    if (value.trim().toLowerCase() === organization.trim().toLowerCase()) return;
    request.current?.abort();
    request.current = null;
    setInventory({ phase: 'idle' });
    setFilters(initialFilters);
    setExportMessage('');
  };

  const loadRepositories = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const selectedOrganization = organization.trim();
    if (!selectedOrganization || request.current) return;

    const controller = new AbortController();
    request.current = controller;
    setInventory({ phase: 'loading' });
    setFilters(initialFilters);
    setExportMessage('');
    try {
      const repositories = await loadOrganizationRepositories(selectedOrganization, controller.signal);
      if (!controller.signal.aborted) {
        setInventory({ phase: 'loaded', organization: selectedOrganization, repositories });
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        const message = error instanceof Error ? error.message : '请稍后重试。';
        setInventory({ phase: 'error', message });
      }
    } finally {
      if (request.current === controller) request.current = null;
    }
  };

  const changeFilters = (update: Partial<RepositoryFilters>) => {
    setFilters((current) => ({ ...current, ...update }));
    setExportMessage('');
  };

  const downloadCsv = () => {
    if (inventory.phase !== 'loaded' || filteredRepos.length === 0) return;
    try {
      const csv = serializeRepositoriesCsv(inventory.organization, filteredRepos);
      const link = document.createElement('a');
      const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
      link.href = url;
      link.download = `orgflow-${inventory.organization}-repositories.csv`;
      try {
        document.body.appendChild(link);
        link.click();
      } finally {
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 0);
      }
      setExportMessage(`已导出 ${filteredRepos.length} 个仓库。`);
    } catch {
      setExportMessage('CSV 导出失败，请重试。');
    }
  };

  const loading = inventory.phase === 'loading';
  const filtersDisabled = inventory.phase !== 'loaded' || inventory.repositories.length === 0;

  return (
    <section className="org-inventory" aria-labelledby="org-inventory-title">
      <header className="org-inventory-heading">
        <div className="org-inventory-heading-icon"><BookOpen size={22} aria-hidden="true" /></div>
        <div>
          <h2 id="org-inventory-title">组织仓库</h2>
          <p>从 GitHub 加载组织的公开仓库并导出筛选结果。</p>
        </div>
      </header>

      <form className="panel org-inventory-source" onSubmit={(event) => void loadRepositories(event)}>
        <label>
          GitHub 组织名
          <input
            type="text"
            value={organization}
            onChange={(event) => changeOrganization(event.target.value)}
            autoCapitalize="none"
            autoComplete="off"
            spellCheck={false}
            required
          />
        </label>
        <button className="btn btn-primary" type="submit" disabled={loading || !organization.trim()}>
          {loading ? '加载中…' : '加载仓库'}
        </button>
      </form>

      <div className="panel org-inventory-results">
        <div className="org-inventory-toolbar">
          <label className="org-inventory-search">
            搜索仓库
            <input
              type="search"
              placeholder="仓库名或描述"
              value={filters.query}
              onChange={(event) => changeFilters({ query: event.target.value })}
              disabled={filtersDisabled}
            />
          </label>
          <label>
            语言
            <select
              value={filters.language}
              onChange={(event) => changeFilters({ language: event.target.value })}
              disabled={filtersDisabled}
            >
              <option value="">全部语言</option>
              {languages.map((language) => <option key={language} value={language}>{language}</option>)}
            </select>
          </label>
          <label>
            状态
            <select
              value={filters.status}
              onChange={(event) => changeFilters({ status: event.target.value as RepositoryFilters['status'] })}
              disabled={filtersDisabled}
            >
              <option value="all">全部状态</option>
              <option value="active">活跃</option>
              <option value="archived">已归档</option>
            </select>
          </label>
          <button className="btn btn-outline" type="button" disabled={filteredRepos.length === 0} onClick={downloadCsv}>
            <Download size={15} aria-hidden="true" /> 导出 CSV
          </button>
        </div>

        <div className="org-inventory-feedback">
          <p role="status" aria-atomic="true">
            {inventory.phase === 'idle' && '请先加载组织仓库。'}
            {loading && '正在从 GitHub 加载仓库…'}
            {inventory.phase === 'loaded' && (
              <>
                {inventory.organization} · {filteredRepos.length} / {inventory.repositories.length} 个公开仓库
                {inventory.repositories.length === 0 && <span>该组织没有公开仓库。</span>}
                {inventory.repositories.length > 0 && filteredRepos.length === 0 && <span>没有符合筛选条件的仓库。</span>}
              </>
            )}
          </p>
          <p aria-live="polite" aria-atomic="true">{exportMessage}</p>
        </div>

        {inventory.phase === 'error' && (
          <p className="org-inventory-error" role="alert">加载仓库失败：{inventory.message}</p>
        )}

        {filteredRepos.length > 0 && (
          <div className="org-inventory-table-scroll" role="region" aria-label="仓库结果" tabIndex={0}>
            <table aria-label="组织仓库清单">
              <thead>
                <tr>
                  <th scope="col">完整名称</th>
                  <th scope="col">描述</th>
                  <th scope="col">主要语言</th>
                  <th scope="col" className="org-inventory-number">星标数</th>
                  <th scope="col" className="org-inventory-number">分叉数</th>
                  <th scope="col">默认分支</th>
                  <th scope="col">归档状态</th>
                  <th scope="col">最近推送时间</th>
                </tr>
              </thead>
              <tbody>
                {filteredRepos.map((repository) => (
                  <tr key={repository.id}>
                    <th scope="row">
                      <a href={repository.html_url} target="_blank" rel="noopener noreferrer">{repository.full_name}</a>
                    </th>
                    <td className="org-inventory-description">{repository.description ?? '—'}</td>
                    <td>{repository.language ?? '—'}</td>
                    <td className="org-inventory-number">{repository.stargazers_count}</td>
                    <td className="org-inventory-number">{repository.forks_count}</td>
                    <td>{repository.default_branch}</td>
                    <td>
                      <span className={repository.archived ? 'org-inventory-archived' : 'org-inventory-active'}>
                        {repository.archived ? '已归档' : '活跃'}
                      </span>
                    </td>
                    <td>{repository.pushed_at ? <time dateTime={repository.pushed_at}>{repository.pushed_at}</time> : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}
