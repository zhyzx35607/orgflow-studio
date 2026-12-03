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
}

export interface DirectoryFilters {
  workspaceId?: string;
  query?: string;
  team?: string;
  location?: string;
  skill?: string;
}

export const teamDirectoryProfiles: TeamDirectoryProfile[] = [
  {
    id: 'mem_qin', workspaceId: 'ws_nebula', name: '秦岳', role: '总经理',
    team: '星云总部', location: '上海', skills: ['组织战略', '业务运营'],
    contactPreferences: ['Email', 'Chat'], email: 'qin.yue@nebula.example', managerId: null,
  },
  {
    id: 'mem_zhou', workspaceId: 'ws_nebula', name: '周牧野', role: '研发总监',
    team: '平台研发中心', location: '上海', skills: ['Platform Strategy', 'System Design', 'Kubernetes'],
    contactPreferences: ['Chat', 'Video call'], email: 'zhou.muye@nebula.example', managerId: 'mem_qin',
  },
  {
    id: 'mem_lin', workspaceId: 'ws_nebula', name: '林知夏', role: '首席平台架构师',
    team: '平台研发中心', location: '上海', skills: ['Kubernetes', 'TypeScript', 'System Design'],
    contactPreferences: ['Chat', 'Email'], email: 'lin.zhixia@nebula.example', managerId: 'mem_zhou',
  },
  {
    id: 'mem_xu', workspaceId: 'ws_nebula', name: '许星河', role: '硬件系统工程师',
    team: '平台研发中心', location: '苏州', skills: ['Embedded Systems', 'C++', 'Hardware Integration'],
    contactPreferences: ['Email'], email: 'xu.xinghe@nebula.example', managerId: 'mem_zhou',
  },
  {
    id: 'mem_yang', workspaceId: 'ws_nebula', name: '杨可', role: '产品经理',
    team: '平台研发中心', location: '杭州', skills: ['Product Discovery', 'Roadmapping', 'User Research'],
    contactPreferences: ['Chat', 'Video call'], email: 'yang.ke@nebula.example', managerId: 'mem_zhou',
  },
  {
    id: 'mem_han', workspaceId: 'ws_nebula', name: '韩雨辰', role: '资深后端工程师',
    team: '平台研发中心', location: '北京', skills: ['Go', 'Kubernetes', 'Observability'],
    contactPreferences: ['Chat'], email: 'han.yuchen@nebula.example', managerId: 'mem_lin',
  },
  {
    id: 'mem_wu', workspaceId: 'ws_nebula', name: '吴清扬', role: '平台可靠性工程师',
    team: '平台研发中心', location: '上海', skills: ['Kubernetes', 'Incident Response', 'Prometheus'],
    contactPreferences: ['Chat', 'Email'], email: 'wu.qingyang@nebula.example', managerId: 'mem_lin',
  },
  {
    id: 'mem_su', workspaceId: 'ws_nebula', name: '苏瑾言', role: '财务风控总监',
    team: '财经与风控部', location: '上海', skills: ['Financial Planning', 'Risk Management'],
    contactPreferences: ['Email', 'Video call'], email: 'su.jinyan@nebula.example', managerId: 'mem_qin',
  },
  {
    id: 'mem_chen', workspaceId: 'ws_nebula', name: '陈予安', role: '供应链合规专家',
    team: '供应链与采购部', location: '深圳', skills: ['Supplier Compliance', 'Procurement', 'ISO 27001'],
    contactPreferences: ['Email'], email: 'chen.yuan@nebula.example', managerId: 'mem_qin',
  },
  {
    id: 'mem_gu', workspaceId: 'ws_harbor', name: '顾清禾', role: '实验室主任',
    team: '分子基因组实验室', location: '上海', skills: ['Genomics', 'Lab Operations', 'Research Leadership'],
    contactPreferences: ['Email', 'Video call'], email: 'gu.qinghe@harbor.example', managerId: null,
  },
  {
    id: 'mem_liu', workspaceId: 'ws_harbor', name: '刘书宁', role: '生物信息学研究员',
    team: '分子基因组实验室', location: '上海', skills: ['Bioinformatics', 'Python', 'Genomics'],
    contactPreferences: ['Chat', 'Email'], email: 'liu.shuning@harbor.example', managerId: 'mem_gu',
  },
  {
    id: 'mem_song', workspaceId: 'ws_harbor', name: '宋以宁', role: '分子遗传学研究员',
    team: '分子基因组实验室', location: '杭州', skills: ['Molecular Genetics', 'CRISPR', 'Lab Safety'],
    contactPreferences: ['Email'], email: 'song.yining@harbor.example', managerId: 'mem_gu',
  },
  {
    id: 'mem_tang', workspaceId: 'ws_harbor', name: '唐书白', role: '质量合规评审员',
    team: '合规与质量办', location: '上海', skills: ['Quality Systems', 'GxP', 'Audit Readiness'],
    contactPreferences: ['Email', 'Video call'], email: 'tang.shubai@harbor.example', managerId: 'mem_gu',
  },
  {
    id: 'mem_he', workspaceId: 'ws_harbor', name: '何文溪', role: '实验质量专员',
    team: '合规与质量办', location: '苏州', skills: ['Quality Control', 'Documentation', 'Lab Safety'],
    contactPreferences: ['Chat'], email: 'he.wenxi@harbor.example', managerId: 'mem_tang',
  },
];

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
