import React, { useEffect, useMemo, useState } from 'react';
import {
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  BriefcaseBusiness,
  Building2,
  Check,
  Clock3,
  Download,
  Mail,
  MapPin,
  Network,
  Search,
  Share2,
  UsersRound,
} from 'lucide-react';
import {
  DirectoryFilters,
  filterDirectoryProfiles,
  getDirectoryOptions,
  saveSchedulingPreferences,
  TeamDirectoryProfile,
  WeeklyWorkingHour,
} from '../data/teamDirectory';
import { generateOrgChartSvg } from '../utils/orgChartSvg';
import { getReportingChain } from '../utils/reportingChain';
import './TeamDirectoryView.css';

const EMPTY_FOREIGN_MANAGER_IDS: string[] = [];

interface TeamDirectoryViewProps {
  workspaceId: string;
  profiles: TeamDirectoryProfile[];
  foreignManagerIds?: string[];
  currentActorId?: string;
  onRequestLeave?: () => void;
}

type DirectoryRoute =
  | { kind: 'profile'; workspaceId: string; value: string }
  | { kind: 'team'; workspaceId: string; value: string }
  | { kind: 'home'; workspaceId: string };

function readDirectoryRoute(): DirectoryRoute | null {
  const parts = window.location.hash.slice(1).split('/');
  if (parts[0] !== 'directory' || !parts[1]) return null;

  const workspaceId = decodeURIComponent(parts[1]);
  if (parts[2] === 'profile' && parts[3]) {
    return { kind: 'profile', workspaceId, value: decodeURIComponent(parts[3]) };
  }
  if (parts[2] === 'team' && parts[3]) {
    return { kind: 'team', workspaceId, value: decodeURIComponent(parts.slice(3).join('/')) };
  }
  return { kind: 'home', workspaceId };
}

function makeProfileHref(workspaceId: string, profileId: string): string {
  return `#directory/${encodeURIComponent(workspaceId)}/profile/${encodeURIComponent(profileId)}`;
}

function makeTeamHref(workspaceId: string, team: string): string {
  return `#directory/${encodeURIComponent(workspaceId)}/team/${encodeURIComponent(team)}`;
}

function initials(name: string): string {
  return Array.from(name).slice(0, 2).join('');
}

const weekdayLabels = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

function defaultWeeklyHours(): WeeklyWorkingHour[] {
  return weekdayLabels.map((_, dayOfWeek) => ({
    dayOfWeek,
    startTime: '09:00',
    endTime: '17:00',
    enabled: dayOfWeek >= 1 && dayOfWeek <= 5,
  }));
}

export const TeamDirectoryView: React.FC<TeamDirectoryViewProps> = ({
  workspaceId,
  profiles,
  foreignManagerIds = EMPTY_FOREIGN_MANAGER_IDS,
  currentActorId,
  onRequestLeave,
}) => {
  const workspaceProfiles = useMemo(
    () => profiles.filter((profile) => profile.workspaceId === workspaceId),
    [profiles, workspaceId],
  );
  const options = useMemo(() => getDirectoryOptions(workspaceProfiles), [workspaceProfiles]);
  const [filters, setFilters] = useState<DirectoryFilters>({ workspaceId, query: '' });
  const [selectedId, setSelectedId] = useState('');
  const [copied, setCopied] = useState(false);
  const [shareMessage, setShareMessage] = useState('');
  const [timezone, setTimezone] = useState('Asia/Shanghai');
  const [workingHours, setWorkingHours] = useState<WeeklyWorkingHour[]>(defaultWeeklyHours);
  const [preferenceMessage, setPreferenceMessage] = useState('');

  useEffect(() => {
    setFilters({ workspaceId, query: '' });
    setSelectedId('');
  }, [workspaceId]);

  useEffect(() => {
    const syncRoute = () => {
      const route = readDirectoryRoute();
      if (!route || route.workspaceId !== workspaceId) return;
      if (route.kind === 'profile') {
        setSelectedId(route.value);
        const profile = workspaceProfiles.find((member) => member.id === route.value);
        setFilters((current) => profile && filterDirectoryProfiles([profile], { ...current, workspaceId }).length > 0
          ? current
          : { workspaceId, query: '' });
      } else if (route.kind === 'team') {
        setSelectedId('');
        setFilters((current) => ({ ...current, workspaceId, team: route.value }));
      } else {
        setSelectedId('');
        setFilters({ workspaceId, query: '' });
      }
    };

    syncRoute();
    window.addEventListener('hashchange', syncRoute);
    window.addEventListener('popstate', syncRoute);
    return () => {
      window.removeEventListener('hashchange', syncRoute);
      window.removeEventListener('popstate', syncRoute);
    };
  }, [workspaceId, workspaceProfiles]);

  const filteredProfiles = useMemo(
    () => filterDirectoryProfiles(workspaceProfiles, { ...filters, workspaceId }),
    [workspaceProfiles, filters, workspaceId],
  );
  const selectedProfile = workspaceProfiles.find((profile) => profile.id === selectedId);
  const isSelectedVisible = Boolean(
    selectedProfile && filteredProfiles.some((profile) => profile.id === selectedProfile.id),
  );
  const reportingChain = useMemo(
    () => selectedProfile
      ? getReportingChain(profiles, workspaceId, selectedProfile.id, foreignManagerIds)
      : null,
    [profiles, workspaceId, selectedProfile?.id, foreignManagerIds],
  );

  useEffect(() => {
    if (!selectedProfile) return;
    setTimezone(selectedProfile.timezone);
    setWorkingHours(selectedProfile.workingHours.map((hours) => ({ ...hours })));
    setPreferenceMessage('');
  }, [selectedProfile?.id, selectedProfile?.timezone, selectedProfile?.workingHours]);

  const updateWorkingHours = (dayOfWeek: number, changes: Partial<WeeklyWorkingHour>) => {
    setWorkingHours((current) => current.map((hours) => hours.dayOfWeek === dayOfWeek
      ? { ...hours, ...changes }
      : hours));
    setPreferenceMessage('');
  };

  const saveProfileScheduling = () => {
    try {
      new Intl.DateTimeFormat('en', { timeZone: timezone }).format();
    } catch {
      setPreferenceMessage('请输入有效的 IANA 时区，例如 Asia/Shanghai。');
      return;
    }
    if (!selectedProfile) return;
    if (workingHours.some((hours) => hours.enabled && (!hours.startTime || !hours.endTime))) {
      setPreferenceMessage('请填写开始和结束时间，或将当天设为休息日。');
      return;
    }
    saveSchedulingPreferences(workspaceId, selectedProfile.id, { timezone, workingHours });
    setPreferenceMessage('排期偏好已保存。');
  };
  const manager = selectedProfile?.managerId
    ? workspaceProfiles.find((profile) => profile.id === selectedProfile.managerId)
    : undefined;
  const siblings = selectedProfile
    ? workspaceProfiles.filter((profile) => selectedProfile.managerId &&
      profile.id !== selectedProfile.id && profile.managerId === selectedProfile.managerId,
    )
    : [];
  const directReports = selectedProfile
    ? workspaceProfiles.filter((profile) => profile.managerId === selectedProfile.id)
    : [];

  const updateFilter = (key: 'query' | 'team' | 'location' | 'skill', value: string) => {
    setFilters((current) => ({ ...current, [key]: value }));
    setCopied(false);
    setShareMessage('');
    if (key === 'team' && value) {
      window.location.hash = makeTeamHref(workspaceId, value).slice(1);
    } else if (key === 'team' && !value) {
      window.history.replaceState(null, '', `#directory/${encodeURIComponent(workspaceId)}`);
    }
  };

  const openProfile = (profile: TeamDirectoryProfile) => {
    setSelectedId(profile.id);
    if (!filteredProfiles.some((member) => member.id === profile.id)) {
      setFilters({ workspaceId, query: '' });
    }
    setCopied(false);
    setShareMessage('');
    window.location.hash = makeProfileHref(workspaceId, profile.id).slice(1);
  };

  const copyShareLink = async (href: string) => {
    const shareUrl = new URL(href, window.location.href).toString();
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      setShareMessage('链接已复制');
    } catch {
      window.location.hash = href.slice(1);
      setShareMessage('无法复制链接，请分享地址栏中的网址。');
    }
    window.setTimeout(() => {
      setCopied(false);
      setShareMessage('');
    }, 1800);
  };

  const downloadOrgChartSvg = () => {
    if (filteredProfiles.length === 0) return;
    const svg = generateOrgChartSvg(filteredProfiles);
    const blob = new Blob([svg], { type: 'image/svg+xml;charset=utf-8' });
    const downloadUrl = URL.createObjectURL(blob);
    const downloadLink = document.createElement('a');
    downloadLink.href = downloadUrl;
    downloadLink.download = `orgflow-team-${new Date().toISOString().slice(0, 10)}.svg`;
    try {
      document.body.appendChild(downloadLink);
      downloadLink.click();
    } finally {
      downloadLink.remove();
      window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 0);
    }
  };

  const teamShareHref = selectedProfile
    ? makeTeamHref(workspaceId, selectedProfile.team)
    : '';

  return (
    <section className="directory-page" aria-label="团队目录">
      <header className="directory-heading">
        <div className="directory-heading-icon"><UsersRound size={20} /></div>
        <div className="directory-heading-copy">
          <h2>团队目录</h2>
          <p>按姓名、岗位、技能、团队或地点查找成员。</p>
          <p className="directory-export-scope" id="directory-export-scope">仅导出当前搜索与筛选范围内的成员，不补齐范围外的上级。</p>
        </div>
        <button
          type="button"
          className="directory-export-button"
          disabled={filteredProfiles.length === 0}
          onClick={downloadOrgChartSvg}
          aria-describedby="directory-export-scope"
        >
          <Download size={14} aria-hidden="true" /> 导出 SVG
        </button>
      </header>

      <div className="directory-layout">
        <aside className="directory-panel directory-search-panel" aria-label="搜索目录成员">
          <label className="directory-search-box">
            <Search size={17} aria-hidden="true" />
            <span className="directory-visually-hidden">搜索成员</span>
            <input
              aria-label="搜索成员"
              placeholder="姓名、岗位或技能"
              value={filters.query ?? ''}
              onChange={(event) => updateFilter('query', event.target.value)}
            />
          </label>

          <div className="directory-filter-grid">
            <label>
              <span>团队</span>
              <select aria-label="按团队筛选" value={filters.team ?? ''} onChange={(event) => updateFilter('team', event.target.value)}>
                <option value="">所有团队</option>
                {options.teams.map((team) => <option key={team} value={team}>{team}</option>)}
              </select>
            </label>
            <label>
              <span>地点</span>
              <select aria-label="按地点筛选" value={filters.location ?? ''} onChange={(event) => updateFilter('location', event.target.value)}>
                <option value="">所有地点</option>
                {options.locations.map((location) => <option key={location} value={location}>{location}</option>)}
              </select>
            </label>
            <label>
              <span>技能</span>
              <select aria-label="按技能筛选" value={filters.skill ?? ''} onChange={(event) => updateFilter('skill', event.target.value)}>
                <option value="">所有技能</option>
                {options.skills.map((skill) => <option key={skill} value={skill}>{skill}</option>)}
              </select>
            </label>
          </div>

          <div className="directory-results-heading">
            <span>成员</span>
            <span>{filteredProfiles.length}</span>
          </div>
          <div className="directory-results" role="list" aria-label="目录成员结果">
            {filteredProfiles.map((profile) => (
              <div role="listitem" key={profile.id}>
                <button
                  className={`directory-person-row${selectedId === profile.id ? ' is-selected' : ''}`}
                  type="button"
                  aria-pressed={selectedId === profile.id}
                  onClick={() => openProfile(profile)}
                >
                  <span className="directory-avatar">{initials(profile.name)}</span>
                  <span className="directory-person-copy">
                    <strong>{profile.name}</strong>
                    <span>{profile.role}</span>
                    <small>{profile.team} · {profile.location}</small>
                  </span>
                  <ArrowUpRight size={15} aria-hidden="true" />
                </button>
              </div>
            ))}
            {filteredProfiles.length === 0 && (
              <p className="directory-empty-results">没有符合筛选条件的成员。</p>
            )}
          </div>
        </aside>

        <div className="directory-detail-column">
          {isSelectedVisible && selectedProfile ? (
            <>
              <section className="directory-panel directory-chart-panel" aria-label="组织关系图">
                <div className="directory-chart-heading">
                  <div className="directory-chart-title">
                    <Network size={18} />
                    <div><h3>汇报链与直接关系</h3><p>选择汇报链中的成员可查看其资料。</p></div>
                  </div>
                  <span className="directory-chart-team">{selectedProfile.team}</span>
                </div>

                {reportingChain && (
                  <section className="directory-chart-lineage-section" role="region" aria-label="成员汇报链">
                    <span className="directory-chart-label">汇报链（从上级到当前成员）</span>
                    <div className="directory-chart-lineage" role="group" aria-label="汇报链">
                      {reportingChain.nodes.map((member, index) => (
                        <React.Fragment key={member.id}>
                          {index > 0 && (
                            <div className="directory-chart-lineage-connector" aria-hidden="true">
                              <ArrowRight size={14} />
                            </div>
                          )}
                          <button
                            type="button"
                            className={`directory-chart-lineage-node is-reporting-chain${member.id === selectedProfile.id ? ' is-current' : ''}${reportingChain.top && member.id === reportingChain.rootId ? ' is-root' : ''}`}
                            data-reporting-chain-member-id={member.id}
                            aria-current={member.id === selectedProfile.id ? 'true' : undefined}
                            aria-label={`查看${member.name}的资料`}
                            onClick={() => openProfile(member)}
                          >
                            <span className="directory-chart-avatar">{initials(member.name)}</span>
                            <span className="directory-chart-lineage-copy">
                              <strong>{member.name}</strong>
                              <small>{member.role}</small>
                            </span>
                            <span className="directory-chart-lineage-badges">
                              {reportingChain.top && member.id === reportingChain.rootId && <span>组织顶层</span>}
                              {member.id === selectedProfile.managerId && <span>直属经理</span>}
                              {member.id === selectedProfile.id && <span>当前所选</span>}
                            </span>
                          </button>
                        </React.Fragment>
                      ))}
                    </div>
                    {reportingChain.status !== 'ok' && (
                      <p className="directory-chart-warning" role="alert">{reportingChain.message}</p>
                    )}
                  </section>
                )}

                <div className="directory-chart">
                  {manager ? (
                    <div className="directory-chart-group directory-chart-manager">
                      <span className="directory-chart-label">直属经理</span>
                      <button type="button" className="directory-chart-node" onClick={() => openProfile(manager)}>
                        <span className="directory-chart-avatar">{initials(manager.name)}</span>
                        <span><strong>{manager.name}</strong><small>{manager.role}</small></span>
                        <ArrowUpRight size={15} />
                      </button>
                    </div>
                  ) : selectedProfile.managerId === null ? (
                    <div className="directory-chart-root"><span>组织顶层</span></div>
                  ) : null}

                  {manager && <div className="directory-chart-connector" aria-hidden="true" />}
                  <div className="directory-chart-group directory-chart-current">
                    <span className="directory-chart-label">当前成员</span>
                    <div className="directory-chart-node is-current" aria-current="true">
                      <span className="directory-chart-avatar">{initials(selectedProfile.name)}</span>
                      <span><strong>{selectedProfile.name}</strong><small>{selectedProfile.role}</small></span>
                      <span className="directory-current-marker">当前所选</span>
                    </div>
                  </div>

                  {siblings.length > 0 && (
                    <div className="directory-chart-group">
                      <span className="directory-chart-label">同级成员 <span>{siblings.length + 1}</span></span>
                      <div className="directory-chart-nodes">
                        {[selectedProfile, ...siblings].map((peer) => (
                          <button
                            key={peer.id}
                            type="button"
                            className={`directory-chart-node directory-peer-node${peer.id === selectedProfile.id ? ' is-current' : ''}`}
                            onClick={() => openProfile(peer)}
                            aria-current={peer.id === selectedProfile.id ? 'true' : undefined}
                          >
                            <span className="directory-chart-avatar">{initials(peer.name)}</span>
                            <span><strong>{peer.name}</strong><small>{peer.role}</small></span>
                            <ArrowUpRight size={15} />
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {directReports.length > 0 && (
                    <div className="directory-chart-group directory-chart-reports">
                      <span className="directory-chart-label">直接下属 <span>{directReports.length}</span></span>
                      <div className="directory-chart-nodes">
                        {directReports.map((report) => (
                          <button key={report.id} type="button" className="directory-chart-node" onClick={() => openProfile(report)}>
                            <span className="directory-chart-avatar">{initials(report.name)}</span>
                            <span><strong>{report.name}</strong><small>{report.role}</small></span>
                            <ArrowDownRight size={15} />
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {!manager && selectedProfile.managerId === null && siblings.length === 0 && directReports.length === 0 && (
                    <p className="directory-no-relations"><BriefcaseBusiness size={16} />该成员没有已记录的汇报关系。</p>
                  )}
                </div>
              </section>
              <section className="directory-panel directory-profile-panel" aria-label={`${selectedProfile.name}的成员资料`}>
                <div className="directory-profile-top">
                  <div className="directory-avatar directory-avatar-large">{initials(selectedProfile.name)}</div>
                  <div className="directory-profile-title">
                    <span className="directory-eyebrow">成员资料</span>
                    <h3>{selectedProfile.name}</h3>
                    <p>{selectedProfile.role}</p>
                  </div>
                  <button
                    className="directory-icon-action"
                    type="button"
                    aria-label="复制成员资料链接"
                    title="复制成员资料链接"
                    onClick={() => void copyShareLink(makeProfileHref(workspaceId, selectedProfile.id))}
                  >
                    {copied ? <Check size={17} /> : <Share2 size={17} />}
                  </button>
                </div>

                <div className="directory-profile-meta">
                  <div><Building2 size={16} /><span>{selectedProfile.team}</span></div>
                  <div><MapPin size={16} /><span>{selectedProfile.location}</span></div>
                  <a href={`mailto:${selectedProfile.email}`}><Mail size={16} /><span>{selectedProfile.email}</span></a>
                </div>

                <div className="directory-profile-section">
                  <h4>技能</h4>
                  <div className="directory-chips">
                    {selectedProfile.skills.map((skill) => <span className="directory-chip" key={skill}>{skill}</span>)}
                  </div>
                </div>
                <div className="directory-profile-section directory-contact-preferences">
                  <h4>联系偏好</h4>
                  <p>{selectedProfile.contactPreferences.join(' · ')}</p>
                </div>
                <div className="directory-profile-section directory-scheduling-preferences">
                  <div className="directory-scheduling-heading">
                    <div><Clock3 size={16} /><h4>排期偏好</h4></div>
                    <span>用于推荐合适的工作时间</span>
                  </div>
                  <label className="directory-timezone-field">
                    <span>时区</span>
                    <input
                      aria-label="时区"
                      value={timezone}
                      onChange={(event) => { setTimezone(event.target.value); setPreferenceMessage(''); }}
                      placeholder="Asia/Shanghai"
                    />
                  </label>
                  <div className="directory-working-hours" aria-label="每周工作时间">
                    {weekdayLabels.map((day, dayOfWeek) => {
                      const hours = workingHours.find((entry) => entry.dayOfWeek === dayOfWeek)
                        ?? { dayOfWeek, startTime: '09:00', endTime: '17:00', enabled: false };
                      return (
                        <div className="directory-working-day" key={day}>
                          <label className="directory-working-day-name">
                            <input
                              aria-label={`${day}工作日`}
                              type="checkbox"
                              checked={hours.enabled}
                              onChange={(event) => updateWorkingHours(dayOfWeek, { enabled: event.target.checked })}
                            />
                            <span>{day}</span>
                          </label>
                          <input
                            aria-label={`${day}上班时间`}
                            type="time"
                            value={hours.startTime}
                            disabled={!hours.enabled}
                            onChange={(event) => updateWorkingHours(dayOfWeek, { startTime: event.target.value })}
                          />
                          <span className="directory-hours-separator">至</span>
                          <input
                            aria-label={`${day}下班时间`}
                            type="time"
                            value={hours.endTime}
                            disabled={!hours.enabled}
                            onChange={(event) => updateWorkingHours(dayOfWeek, { endTime: event.target.value })}
                          />
                        </div>
                      );
                    })}
                  </div>
                  <div className="directory-scheduling-actions">
                    <button type="button" className="directory-save-scheduling" onClick={saveProfileScheduling}>
                      保存排期偏好
                    </button>
                    {preferenceMessage && <span className="directory-scheduling-status" role="status">{preferenceMessage}</span>}
                  </div>
                </div>
                <div className="directory-profile-actions">
                  <button className="directory-contact-button" type="button" onClick={() => window.location.href = `mailto:${selectedProfile.email}`}>
                    <Mail size={16} /> 联系成员
                  </button>
                  {selectedProfile.id === currentActorId && onRequestLeave && (
                    <button className="directory-team-link" type="button" onClick={onRequestLeave}>
                      申请休假
                    </button>
                  )}
                  <a className="directory-team-link" href={teamShareHref} onClick={() => { setFilters({ workspaceId, query: '', team: selectedProfile.team }); setSelectedId(''); }}>
                    <Share2 size={15} /> 分享{selectedProfile.team}
                  </a>
                  {shareMessage && <span className="directory-copy-status" role="status">{shareMessage}</span>}
                </div>
              </section>

            </>
          ) : (
            <section className="directory-panel directory-empty-profile">
              <div className="directory-empty-icon"><UsersRound size={23} /></div>
              <h3>选择一位成员</h3>
              <p>选择搜索结果以查看成员资料和上下级关系。</p>
            </section>
          )}
        </div>
      </div>
    </section>
  );
};
