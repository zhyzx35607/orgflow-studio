import { describe, expect, it } from 'vitest';
import { createDefaultSeedBundle } from './seedData';
import { createTeamDirectoryProfiles, filterDirectoryProfiles, getDirectoryOptions } from './teamDirectory';

const seed = createDefaultSeedBundle();
const profiles = createTeamDirectoryProfiles(seed.members, seed.departments);

describe('team directory filtering', () => {
  it('uses the active workspace seed roster and combines search, skill, team, and location filters', () => {
    expect(profiles.map((profile) => profile.id)).toEqual(seed.members.map((member) => member.id));
    expect(profiles.find((profile) => profile.id === 'mem_lin')).toMatchObject({
      name: '林知夏', role: '首席平台架构师', team: '平台研发中心', email: 'lin.zhixia@nebula.example',
    });

    const results = filterDirectoryProfiles(profiles, {
      workspaceId: 'ws_nebula',
      query: 'kubernetes',
      team: '平台研发中心',
      location: '上海',
      skill: 'Kubernetes',
    });

    expect(results.map((profile) => profile.id)).toEqual(['mem_lin', 'mem_zhou']);
    expect(filterDirectoryProfiles(profiles, { query: 'system design' }).map((profile) => profile.id))
      .toContain('mem_lin');
    expect(filterDirectoryProfiles(profiles, {
      workspaceId: 'ws_nebula', team: '平台研发中心', location: '苏州', skill: 'C++',
    }).map((profile) => profile.id)).toEqual(['mem_xu']);
    expect(filterDirectoryProfiles(profiles, { workspaceId: 'ws_harbor', query: 'kubernetes' }))
      .toEqual([]);
  });

  it('offers distinct filter values for the profiles in the current workspace', () => {
    const options = getDirectoryOptions(filterDirectoryProfiles(profiles, { workspaceId: 'ws_harbor' }));
    expect(options.teams).toEqual(['分子基因组实验室', '合规与质量办']);
    expect(options.locations).toEqual(['上海']);
    expect(options.skills).toContain('Genomics');
    expect(options.skills).not.toContain('Kubernetes');
  });
});
