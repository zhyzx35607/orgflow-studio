import { DepartmentNode, WorkspaceMember } from '../types/domain';

export interface TeamDirectoryProfile {
  id: string;
  workspaceId: string;
  name: string;
  role: string;
  team: string;
  location: string;
  skills: string[];
  contactPreferences: string[];
  email: string;
  managerId: string | null;
  timezone: string;
  workingHours: WeeklyWorkingHour[];
}

export interface WeeklyWorkingHour {
  dayOfWeek: number;
  startTime: string;
  endTime: string;
  enabled: boolean;
}

export interface SchedulingPreferences {
  timezone: string;
  workingHours: WeeklyWorkingHour[];
}

export interface DirectoryFilters {
  workspaceId?: string;
  query?: string;
  team?: string;
  location?: string;
  skill?: string;
}

type DirectoryEnrichment = Pick<TeamDirectoryProfile, 'location' | 'skills' | 'contactPreferences' | 'managerId'>;

const schedulingPreferencesStorageKey = 'orgflow.directory.scheduling-preferences';

function defaultWorkingHours(): WeeklyWorkingHour[] {
  return Array.from({ length: 7 }, (_, dayOfWeek) => ({
    dayOfWeek,
    startTime: '09:00',
    endTime: '17:00',
    enabled: dayOfWeek >= 1 && dayOfWeek <= 5,
  }));
}

function readSchedulingPreferences(): Record<string, SchedulingPreferences> {
  try {
    return JSON.parse(localStorage.getItem(schedulingPreferencesStorageKey) ?? '{}') as Record<string, SchedulingPreferences>;
  } catch {
    return {};
  }
}

export function saveSchedulingPreferences(
  workspaceId: string,
  profileId: string,
  preferences: SchedulingPreferences,
): void {
  const saved = readSchedulingPreferences();
  saved[`${workspaceId}:${profileId}`] = preferences;
  localStorage.setItem(schedulingPreferencesStorageKey, JSON.stringify(saved));
}

const directoryEnrichmentByMemberId: Record<string, DirectoryEnrichment> = {
  mem_lin: {
    location: '上海', skills: ['Kubernetes', 'TypeScript', 'System Design'],
    contactPreferences: ['Chat', 'Email'], managerId: 'mem_zhou',
  },
  mem_zhou: {
    location: '上海', skills: ['Platform Strategy', 'System Design', 'Kubernetes'],
    contactPreferences: ['Chat', 'Video call'], managerId: null,
  },
  mem_chen: {
    location: '深圳', skills: ['Supplier Compliance', 'Procurement', 'ISO 27001'],
    contactPreferences: ['Email'], managerId: null,
  },
  mem_su: {
    location: '上海', skills: ['Financial Planning', 'Risk Management'],
    contactPreferences: ['Email', 'Video call'], managerId: null,
  },
  mem_xu: {
    location: '苏州', skills: ['Embedded Systems', 'C++', 'Hardware Integration'],
    contactPreferences: ['Email'], managerId: 'mem_zhou',
  },
  mem_gu: {
    location: '上海', skills: ['Genomics', 'Lab Operations', 'Research Leadership'],
    contactPreferences: ['Email', 'Video call'], managerId: null,
  },
  mem_tang: {
    location: '上海', skills: ['Quality Systems', 'GxP', 'Audit Readiness'],
    contactPreferences: ['Email', 'Video call'], managerId: 'mem_gu',
  },
};

/** Enriches the active workspace roster with directory-only profile details. */
export function createTeamDirectoryProfiles(
  members: WorkspaceMember[],
  departments: DepartmentNode[],
): TeamDirectoryProfile[] {
  const schedulingPreferences = readSchedulingPreferences();

  return members.map((member) => {
    const enrichment = directoryEnrichmentByMemberId[member.id];
    const department = departments.find((candidate) =>
      candidate.id === member.departmentId && candidate.workspaceId === member.workspaceId,
    );
    const scheduling = schedulingPreferences[`${member.workspaceId}:${member.id}`];

    return {
      id: member.id,
      workspaceId: member.workspaceId,
      name: member.name,
      role: member.title,
      team: department?.name ?? member.departmentId,
      location: enrichment?.location ?? 'Not specified',
      skills: enrichment?.skills ?? [],
      contactPreferences: enrichment?.contactPreferences ?? [],
      email: member.email,
      managerId: enrichment?.managerId ?? null,
      timezone: scheduling?.timezone ?? 'Asia/Shanghai',
      workingHours: scheduling?.workingHours ?? defaultWorkingHours(),
    };
  });
}

export function filterDirectoryProfiles(
  profiles: TeamDirectoryProfile[],
  filters: DirectoryFilters,
): TeamDirectoryProfile[] {
  const query = filters.query?.trim().toLocaleLowerCase();
  const skill = filters.skill?.toLocaleLowerCase();

  return profiles.filter((profile) => {
    const searchableText = [profile.name, profile.role, profile.team, profile.location, ...profile.skills]
      .join(' ')
      .toLocaleLowerCase();

    return (!filters.workspaceId || profile.workspaceId === filters.workspaceId)
      && (!query || searchableText.includes(query))
      && (!filters.team || profile.team === filters.team)
      && (!filters.location || profile.location === filters.location)
      && (!skill || profile.skills.some((item) => item.toLocaleLowerCase() === skill));
  });
}

export function getDirectoryOptions(profiles: TeamDirectoryProfile[]) {
  const teams = new Set<string>();
  const locations = new Set<string>();
  const skills = new Set<string>();

  profiles.forEach((profile) => {
    teams.add(profile.team);
    locations.add(profile.location);
    profile.skills.forEach((skill) => skills.add(skill));
  });

  const sorted = (values: Set<string>) => [...values].sort((left, right) => left.localeCompare(right, 'zh-CN'));
  return { teams: sorted(teams), locations: sorted(locations), skills: sorted(skills) };
}
