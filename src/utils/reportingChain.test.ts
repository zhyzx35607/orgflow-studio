import { describe, expect, it } from 'vitest';
import type { TeamDirectoryProfile } from '../data/teamDirectory';
import { getReportingChain } from './reportingChain';

function makeProfile(
  id: string,
  managerId: string | null,
  changes: Partial<TeamDirectoryProfile> = {},
): TeamDirectoryProfile {
  return {
    id,
    workspaceId: 'workspace-a',
    name: `成员 ${id}`,
    role: `岗位 ${id}`,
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

describe('getReportingChain', () => {
  it('returns a complete deep reporting path from the organization root to the selected member', () => {
    const profiles = [
      makeProfile('root', null),
      makeProfile('director', 'root'),
      makeProfile('manager', 'director'),
      makeProfile('selected', 'manager'),
    ];

    const result = getReportingChain(profiles, 'workspace-a', 'selected');

    expect(result).toMatchObject({
      status: 'ok',
      rootId: 'root',
      top: true,
      message: '已找到完整汇报链。',
    });
    expect(result.nodes.map((profile) => profile.id)).toEqual(['root', 'director', 'manager', 'selected']);
  });

  it('keeps the selected member and reports a missing manager when the manager record is absent', () => {
    const selected = makeProfile('selected', 'missing-manager', { name: '林然' });

    const result = getReportingChain([selected], 'workspace-a', selected.id);

    expect(result).toMatchObject({
      status: 'missing-manager',
      rootId: 'selected',
      top: false,
      message: '汇报链在成员「林然」处中断，找不到直属经理「missing-manager」。',
    });
    expect(result.nodes.map((profile) => profile.id)).toEqual(['selected']);
  });

  it('distinguishes a manager that exists only in another workspace', () => {
    const selected = makeProfile('selected', 'manager', { name: '林然' });
    const foreignManager = makeProfile('manager', null, {
      workspaceId: 'workspace-b',
      name: '外部经理',
    });

    const result = getReportingChain([selected, foreignManager], 'workspace-a', selected.id);

    expect(result).toMatchObject({
      status: 'cross-workspace',
      rootId: 'selected',
      top: false,
      message: '汇报链在成员「林然」处中断，直属经理「manager」属于其他工作区。',
    });
    expect(result.nodes.map((profile) => profile.id)).toEqual(['selected']);
  });

  it('distinguishes a foreign manager using snapshot ID metadata without their profile', () => {
    const selected = makeProfile('selected', 'manager', { name: '林然' });

    const result = getReportingChain([selected], 'workspace-a', selected.id, ['manager']);

    expect(result).toMatchObject({
      status: 'cross-workspace',
      rootId: 'selected',
      top: false,
      message: '汇报链在成员「林然」处中断，直属经理「manager」属于其他工作区。',
    });
    expect(result.nodes.map((profile) => profile.id)).toEqual(['selected']);
  });

  it('stops at a self-reporting member without inventing an organization root', () => {
    const selected = makeProfile('self', 'self', { name: '林然' });

    const result = getReportingChain([selected], 'workspace-a', selected.id);

    expect(result).toMatchObject({
      status: 'cycle',
      rootId: 'self',
      top: false,
      message: '汇报链检测到循环关系，已停止重复追溯。',
    });
    expect(result.nodes.map((profile) => profile.id)).toEqual(['self']);
  });

  it('stops a multi-member cycle after retaining each visited member once', () => {
    const profiles = [
      makeProfile('first', 'second'),
      makeProfile('second', 'first'),
      makeProfile('selected', 'second'),
    ];

    const result = getReportingChain(profiles, 'workspace-a', 'selected');

    expect(result).toMatchObject({
      status: 'cycle',
      rootId: 'first',
      top: false,
      message: '汇报链检测到循环关系，已停止重复追溯。',
    });
    expect(result.nodes.map((profile) => profile.id)).toEqual(['first', 'second', 'selected']);
  });

  it('returns no fabricated members when the selected profile is not in the requested workspace', () => {
    const foreignProfile = makeProfile('selected', null, { workspaceId: 'workspace-b' });

    const result = getReportingChain([foreignProfile], 'workspace-a', 'selected');

    expect(result).toMatchObject({
      status: 'missing-manager',
      rootId: null,
      top: false,
      message: '未找到所选工作区中的成员。',
    });
    expect(result.nodes).toEqual([]);
  });
});
