import { describe, expect, it } from 'vitest';
import { filterDirectoryProfiles, getDirectoryOptions, teamDirectoryProfiles } from './teamDirectory';

describe('team directory filtering', () => {
  it('combines workspace, skill, team, and location filters with case-insensitive text search', () => {
    const results = filterDirectoryProfiles(teamDirectoryProfiles, {
      workspaceId: 'ws_nebula',
      query: 'kubernetes',
      team: '平台研发中心',
      location: '上海',
      skill: 'Kubernetes',
    });

    expect(results.map((profile) => profile.id)).toEqual(['mem_zhou', 'mem_lin', 'mem_wu']);
    expect(filterDirectoryProfiles(teamDirectoryProfiles, { query: 'system design' }).map((profile) => profile.id))
      .toContain('mem_lin');
    expect(filterDirectoryProfiles(teamDirectoryProfiles, { workspaceId: 'ws_harbor', query: 'kubernetes' }))
      .toEqual([]);
  });

  it('offers distinct filter values for the profiles in the current workspace', () => {
    const options = getDirectoryOptions(filterDirectoryProfiles(teamDirectoryProfiles, { workspaceId: 'ws_harbor' }));
    expect(options.teams).toEqual(['分子基因组实验室', '合规与质量办']);
    expect(options.locations).toEqual(['杭州', '上海', '苏州']);
    expect(options.skills).toContain('Bioinformatics');
    expect(options.skills).not.toContain('Kubernetes');
  });
});
