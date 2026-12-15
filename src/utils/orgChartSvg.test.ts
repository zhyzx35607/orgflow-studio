import { describe, expect, it } from 'vitest';
import { filterDirectoryProfiles, type TeamDirectoryProfile } from '../data/teamDirectory';
import { generateOrgChartSvg } from './orgChartSvg';

function createProfile(id: string, overrides: Partial<TeamDirectoryProfile> = {}): TeamDirectoryProfile {
  return {
    id,
    workspaceId: 'workspace-a',
    name: `姓名 ${id}`,
    role: `岗位 ${id}`,
    team: '研发团队',
    location: '上海',
    skills: [],
    contactPreferences: [],
    email: `${id}@example.invalid`,
    managerId: null,
    timezone: 'Asia/Shanghai',
    workingHours: [],
    ...overrides,
  };
}

function parseSvg(markup: string): SVGSVGElement {
  const document = new DOMParser().parseFromString(markup, 'image/svg+xml');
  expect(document.querySelector('parsererror')).toBeNull();
  expect(document.documentElement.localName).toBe('svg');
  expect(document.documentElement.namespaceURI).toBe('http://www.w3.org/2000/svg');
  return document.documentElement as unknown as SVGSVGElement;
}

function getMemberIds(svg: SVGSVGElement): string[] {
  return Array.from(svg.querySelectorAll('g[data-member-id]'), (node) => node.getAttribute('data-member-id') ?? '');
}

function getReportingPairs(svg: SVGSVGElement): string[][] {
  return Array.from(svg.querySelectorAll('path[data-reporting-from][data-reporting-to]'), (path) => [
    path.getAttribute('data-reporting-from') ?? '',
    path.getAttribute('data-reporting-to') ?? '',
  ]).sort((left, right) => left.join(':').localeCompare(right.join(':')));
}

function getMemberText(svg: SVGSVGElement, memberId: string): string {
  const member = Array.from(svg.querySelectorAll('g[data-member-id]'))
    .find((node) => node.getAttribute('data-member-id') === memberId);
  expect(member).toBeDefined();
  return Array.from(member?.querySelectorAll('text') ?? [], (text) => text.textContent ?? '').join('');
}

describe('generateOrgChartSvg', () => {
  it('retains every name and role across three levels, siblings, and multiple roots', () => {
    const profiles = [
      createProfile('director'),
      createProfile('lead', { managerId: 'director' }),
      createProfile('peer', { managerId: 'director' }),
      createProfile('engineer', { managerId: 'lead' }),
      createProfile('independent'),
    ];

    const svg = parseSvg(generateOrgChartSvg(profiles, '研发组织架构'));

    expect(getMemberIds(svg).sort()).toEqual(profiles.map((profile) => profile.id).sort());
    for (const profile of profiles) {
      const text = getMemberText(svg, profile.id);
      expect(text).toContain(profile.name);
      expect(text).toContain(profile.role);
    }
    expect(getReportingPairs(svg)).toEqual([
      ['director', 'lead'],
      ['director', 'peer'],
      ['lead', 'engineer'],
    ]);
  });

  it('only connects reporting relationships inside the same workspace', () => {
    const profiles = [
      createProfile('manager'),
      createProfile('local-report', { managerId: 'manager' }),
      createProfile('foreign-report', { workspaceId: 'workspace-b', managerId: 'manager' }),
    ];

    const svg = parseSvg(generateOrgChartSvg(profiles));

    expect(getMemberIds(svg).sort()).toEqual(['foreign-report', 'local-report', 'manager']);
    expect(getReportingPairs(svg)).toEqual([['manager', 'local-report']]);
  });

  it('does not add excluded members or managers back into a filtered export', () => {
    const profiles = [
      createProfile('excluded-manager', { team: '管理团队' }),
      createProfile('selected-report', { managerId: 'excluded-manager' }),
      createProfile('excluded-peer', { team: '其他团队', managerId: 'excluded-manager' }),
    ];
    const selectedProfiles = filterDirectoryProfiles(profiles, { team: '研发团队' });

    const svg = parseSvg(generateOrgChartSvg(selectedProfiles));

    expect(getMemberIds(svg)).toEqual(['selected-report']);
    expect(getReportingPairs(svg)).toEqual([]);
    expect(svg.textContent).not.toContain('姓名 excluded-manager');
    expect(svg.textContent).not.toContain('姓名 excluded-peer');
  });

  it('escapes XML-sensitive names, roles, identifiers, and titles without losing text', () => {
    const manager = createProfile('manager<&"\'>');
    const report = createProfile('report<&"\'>', {
      name: '研发 <平台> & "体验" > 安全',
      role: '负责人 \'战略\' & <协作> "交付"',
      managerId: manager.id,
    });
    const title = '团队 <组织> & "职责" \'汇报\'';

    const svg = parseSvg(generateOrgChartSvg([manager, report], title));

    expect(getMemberIds(svg).sort()).toEqual([manager.id, report.id].sort());
    expect(getMemberText(svg, report.id)).toContain(report.name);
    expect(getMemberText(svg, report.id)).toContain(report.role);
    expect(svg.textContent).toContain(title);
    expect(getReportingPairs(svg)).toEqual([[manager.id, report.id]]);
    expect(svg.querySelector('平台, 协作, 组织')).toBeNull();
  });

  it('returns valid, node-free SVG for an empty selection', () => {
    const svg = parseSvg(generateOrgChartSvg([]));

    expect(getMemberIds(svg)).toEqual([]);
    expect(getReportingPairs(svg)).toEqual([]);
  });

  it('preserves complete long names and roles instead of truncating them', () => {
    const profile = createProfile('long-labels', {
      name: '跨区域组织协作与创新平台负责人'.repeat(6),
      role: '高级研发战略、技术架构与跨部门协同交付负责人'.repeat(8),
    });

    const svg = parseSvg(generateOrgChartSvg([profile]));

    expect(getMemberIds(svg)).toEqual([profile.id]);
    expect(getMemberText(svg, profile.id)).toContain(profile.name);
    expect(getMemberText(svg, profile.id)).toContain(profile.role);
  });

  it('returns each member once even when reporting relationships contain cycles', () => {
    const profiles = [
      createProfile('first', { managerId: 'third' }),
      createProfile('second', { managerId: 'first' }),
      createProfile('third', { managerId: 'second' }),
      createProfile('self', { managerId: 'self' }),
    ];

    const svg = parseSvg(generateOrgChartSvg(profiles));

    expect(getMemberIds(svg).sort()).toEqual(['first', 'second', 'self', 'third']);
    for (const profile of profiles) {
      expect(getMemberText(svg, profile.id)).toContain(profile.name);
    }
  });
});
