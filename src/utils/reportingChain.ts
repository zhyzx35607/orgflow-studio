import type { TeamDirectoryProfile } from '../data/teamDirectory';

export type ReportingChainStatus = 'ok' | 'missing-manager' | 'cross-workspace' | 'cycle';

export interface ReportingChainResult {
  nodes: TeamDirectoryProfile[];
  status: ReportingChainStatus;
  top: boolean;
  rootId: string | null;
  message: string;
}

/** Returns the selected profile's known manager chain, ordered from its top to the selection. */
export function getReportingChain(
  profiles: TeamDirectoryProfile[],
  workspaceId: string,
  profileId: string,
  foreignManagerIds: string[] = [],
): ReportingChainResult {
  const profilesById = new Map<string, TeamDirectoryProfile>();
  for (const profile of profiles) {
    if (profile.workspaceId === workspaceId && !profilesById.has(profile.id)) {
      profilesById.set(profile.id, profile);
    }
  }

  const selectedProfile = profilesById.get(profileId);
  if (!selectedProfile) {
    return {
      nodes: [],
      status: 'missing-manager',
      top: false,
      rootId: null,
      message: '未找到所选工作区中的成员。',
    };
  }

  const chain: TeamDirectoryProfile[] = [selectedProfile];
  const visitedIds = new Set<string>([selectedProfile.id]);
  const foreignManagerIdSet = new Set(foreignManagerIds);
  let currentProfile = selectedProfile;
  let status: ReportingChainStatus = 'ok';
  let top = false;
  let message = '已找到完整汇报链。';

  while (currentProfile.managerId !== null) {
    const managerId = currentProfile.managerId;
    const manager = profilesById.get(managerId);

    if (manager) {
      if (visitedIds.has(manager.id)) {
        status = 'cycle';
        message = '汇报链检测到循环关系，已停止重复追溯。';
        break;
      }

      chain.push(manager);
      visitedIds.add(manager.id);
      currentProfile = manager;
      continue;
    }

    const managerInAnotherWorkspace = foreignManagerIdSet.has(managerId) || profiles.some(
      (profile) => profile.id === managerId && profile.workspaceId !== workspaceId,
    );

    if (managerInAnotherWorkspace) {
      status = 'cross-workspace';
      message = `汇报链在成员「${currentProfile.name}」处中断，直属经理「${managerId}」属于其他工作区。`;
    } else {
      status = 'missing-manager';
      message = `汇报链在成员「${currentProfile.name}」处中断，找不到直属经理「${managerId}」。`;
    }
    break;
  }

  if (currentProfile.managerId === null) {
    top = true;
  }

  const nodes = chain.reverse();

  return {
    nodes,
    status,
    top,
    rootId: nodes[0]?.id ?? null,
    message,
  };
}
