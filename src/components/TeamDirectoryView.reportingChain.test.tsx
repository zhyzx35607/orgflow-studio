import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { TeamDirectoryProfile } from '../data/teamDirectory';
import { TeamDirectoryView } from './TeamDirectoryView';

function makeProfile(
  id: string,
  name: string,
  role: string,
  managerId: string | null,
  changes: Partial<TeamDirectoryProfile> = {},
): TeamDirectoryProfile {
  return {
    id,
    name,
    role,
    workspaceId: 'workspace-a',
    team: '研发团队',
    location: '上海',
    skills: [],
    contactPreferences: [],
    email: `${id}@example.invalid`,
    managerId,
    timezone: 'Asia/Shanghai',
    workingHours: [],
    ...changes,
  };
}

function reportingChainRegion() {
  return screen.getByRole('region', { name: '成员汇报链' });
}

function chainNodeIds() {
  const chain = within(reportingChainRegion()).getByRole('group', { name: '汇报链' });
  return within(chain).getAllByRole('button').map((button) => button.dataset.reportingChainMemberId);
}

function directoryResults() {
  return within(screen.getByRole('list', { name: '目录成员结果' }));
}

function openProfileButton(name: string, role: string) {
  return directoryResults().getByRole('button', {
    name: (accessibleName) => accessibleName.includes(name) && accessibleName.includes(role),
  });
}

function renderAtProfile(profiles: TeamDirectoryProfile[], profileId: string, foreignManagerIds?: string[]) {
  window.history.replaceState(null, '', `#directory/workspace-a/profile/${profileId}`);
  return render(
    <TeamDirectoryView
      workspaceId="workspace-a"
      profiles={profiles}
      foreignManagerIds={foreignManagerIds}
    />,
  );
}

beforeEach(() => {
  window.history.replaceState(null, '', '#directory/workspace-a');
});

afterEach(() => {
  cleanup();
  window.history.replaceState(null, '', '/');
});

describe('TeamDirectoryView reporting chain', () => {
  it('shows a complete deep path and selects same-named members by their distinct IDs', async () => {
    const profiles = [
      makeProfile('root', '林然', '平台负责人', null),
      makeProfile('director', '李青', '研发总监', 'root'),
      makeProfile('lead', '周明', '架构经理', 'director'),
      makeProfile('engineer', '陈一', '平台工程师', 'lead'),
      makeProfile('designer', '陈一', '产品设计师', null),
    ];
    render(<TeamDirectoryView workspaceId="workspace-a" profiles={profiles} />);

    fireEvent.click(openProfileButton('陈一', '平台工程师'));

    await waitFor(() => expect(chainNodeIds()).toEqual(['root', 'director', 'lead', 'engineer']));
    const root = within(reportingChainRegion()).getByRole('button', { name: '查看林然的资料' });
    expect(within(root).getByText('组织顶层')).toBeTruthy();
    expect(within(reportingChainRegion()).getByRole('button', { name: '查看陈一的资料' })
      .getAttribute('aria-current')).toBe('true');

    fireEvent.click(openProfileButton('陈一', '产品设计师'));

    await waitFor(() => expect(chainNodeIds()).toEqual(['designer']));
    expect(within(reportingChainRegion()).getByText('组织顶层')).toBeTruthy();
    expect(window.location.hash).toContain('/profile/designer');
  });

  it('opens an ancestor from the chain when the ancestor is outside the current search results', async () => {
    const profiles = [
      makeProfile('root', '林然', '平台负责人', null),
      makeProfile('manager', '李青', '架构经理', 'root'),
      makeProfile('leaf', '陈一', '平台工程师', 'manager'),
    ];
    render(<TeamDirectoryView workspaceId="workspace-a" profiles={profiles} />);

    fireEvent.change(screen.getByRole('textbox', { name: '搜索成员' }), { target: { value: '陈一' } });
    fireEvent.click(openProfileButton('陈一', '平台工程师'));

    await waitFor(() => expect(chainNodeIds()).toEqual(['root', 'manager', 'leaf']));
    expect(directoryResults().queryByRole('button', { name: /李青/ })).toBeNull();
    expect(directoryResults().getAllByRole('listitem')).toHaveLength(1);

    fireEvent.click(within(reportingChainRegion()).getByRole('button', { name: '查看李青的资料' }));

    expect(await screen.findByRole('region', { name: '李青的成员资料' })).toBeTruthy();
    expect(chainNodeIds()).toEqual(['root', 'manager']);
    expect(window.location.hash).toBe('#directory/workspace-a/profile/manager');
  });

  it.each([
    {
      description: 'a missing manager',
      selected: makeProfile('selected', '林然', '工程师', 'missing-manager'),
      profiles: [] as TeamDirectoryProfile[],
      warning: '汇报链在成员「林然」处中断，找不到直属经理「missing-manager」。',
    },
    {
      description: 'a manager from another workspace',
      selected: makeProfile('selected', '林然', '工程师', 'foreign-manager'),
      profiles: [makeProfile('foreign-manager', '外部经理', '经理', null, { workspaceId: 'workspace-b' })],
      warning: '汇报链在成员「林然」处中断，直属经理「foreign-manager」属于其他工作区。',
    },
  ])('shows a warning and preserves the selected profile when the chain has $description', async ({ selected, profiles, warning }) => {
    renderAtProfile([...profiles, selected], selected.id);

    await waitFor(() => expect(chainNodeIds()).toEqual([selected.id]));
    expect(within(reportingChainRegion()).getByRole('alert').textContent).toBe(warning);
    const chart = screen.getByRole('region', { name: '组织关系图' });
    expect(within(chart).queryByText('组织顶层')).toBeNull();
    expect(screen.getByRole('region', { name: `${selected.name}的成员资料` })).toBeTruthy();
  });

  it('recognizes a foreign manager from snapshot metadata without exposing their profile', async () => {
    const selected = makeProfile('selected', '林然', '工程师', 'foreign-manager');
    renderAtProfile([selected], selected.id, ['foreign-manager']);

    await waitFor(() => expect(chainNodeIds()).toEqual([selected.id]));
    expect(within(reportingChainRegion()).getByRole('alert').textContent)
      .toBe('汇报链在成员「林然」处中断，直属经理「foreign-manager」属于其他工作区。');
    expect(screen.queryByRole('region', { name: '外部经理的成员资料' })).toBeNull();
  });

  it.each([
    {
      description: 'a self-reference',
      selected: makeProfile('selected', '林然', '工程师', 'selected'),
      profiles: [] as TeamDirectoryProfile[],
      expectedIds: ['selected'],
    },
    {
      description: 'a multi-member cycle',
      selected: makeProfile('selected', '林然', '工程师', 'second'),
      profiles: [
        makeProfile('first', '第一位经理', '经理', 'second'),
        makeProfile('second', '第二位经理', '经理', 'first'),
      ],
      expectedIds: ['first', 'second', 'selected'],
    },
  ])('stops traversing $description without presenting a false root', async ({ selected, profiles, expectedIds }) => {
    renderAtProfile([...profiles, selected], selected.id);

    await waitFor(() => expect(chainNodeIds()).toEqual(expectedIds));
    expect(within(reportingChainRegion()).getByRole('alert').textContent)
      .toBe('汇报链检测到循环关系，已停止重复追溯。');
    const chart = screen.getByRole('region', { name: '组织关系图' });
    expect(within(chart).queryByText('组织顶层')).toBeNull();
  });

  it('shows no reporting path and disables SVG export when a search has no results', () => {
    const profiles = [makeProfile('member', '林然', '工程师', null)];
    render(<TeamDirectoryView workspaceId="workspace-a" profiles={profiles} />);

    const search = screen.getByRole('textbox', { name: '搜索成员' });
    fireEvent.change(search, { target: { value: '没有这个人' } });

    expect(directoryResults().queryAllByRole('listitem')).toHaveLength(0);
    expect(screen.queryByRole('region', { name: '成员汇报链' })).toBeNull();
    expect(screen.getByRole<HTMLButtonElement>('button', { name: '导出 SVG' }).disabled).toBe(true);
  });
});
