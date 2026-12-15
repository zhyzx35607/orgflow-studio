import { describe, expect, it } from 'vitest';
import { createDefaultSeedBundle } from './seedData';
import {
  createTeamDirectoryProfiles,
  filterDirectoryProfiles,
  getDirectoryOptions,
  saveSchedulingPreferences,
} from './teamDirectory';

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

  it('keeps the roster reporting hierarchy instead of hard-coded directory relationships', () => {
    expect(profiles.find((profile) => profile.id === 'mem_lin')?.managerId).toBeNull();
    expect(profiles.find((profile) => profile.id === 'mem_zhou')?.managerId).toBe('mem_lin');
    expect(profiles.find((profile) => profile.id === 'mem_xu')?.managerId).toBe('mem_zhou');

    const updatedMembers = seed.members.map((member) => ({
      ...member,
      managerId: member.id === 'mem_zhou' ? 'mem_su' : undefined,
    }));
    const updatedProfiles = createTeamDirectoryProfiles(updatedMembers, seed.departments);
    expect(updatedProfiles.find((profile) => profile.id === 'mem_zhou')?.managerId).toBe('mem_su');
    expect(updatedProfiles.find((profile) => profile.id === 'mem_tang')?.managerId).toBeNull();
  });

  it('defaults to a weekday schedule and reloads saved timezone preferences', () => {
    const lin = profiles.find((profile) => profile.id === 'mem_lin');
    expect(lin?.timezone).toBe('Asia/Shanghai');
    expect(lin?.workingHours.filter((hours) => hours.enabled).map((hours) => hours.dayOfWeek))
      .toEqual([1, 2, 3, 4, 5]);

    saveSchedulingPreferences('ws_nebula', 'mem_lin', {
      timezone: 'Europe/London',
      workingHours: [{ dayOfWeek: 1, startTime: '22:00', endTime: '02:00', enabled: true }],
    });
    const saved = createTeamDirectoryProfiles(seed.members, seed.departments)
      .find((profile) => profile.id === 'mem_lin');
    expect(saved).toMatchObject({ timezone: 'Europe/London' });
    expect(saved?.workingHours[0]).toEqual({
      dayOfWeek: 1, startTime: '22:00', endTime: '02:00', enabled: true,
    });
    localStorage.removeItem('orgflow.directory.scheduling-preferences');
  });
});
