import React, { useEffect, useMemo, useState } from 'react';
import {
  ArrowDownRight,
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
import { ProjectTask, WorkspaceMember } from '../types/domain';
import { AssigneeWorkloadView } from './AssigneeWorkloadView';
import { generateOrgChartSvg } from '../utils/orgChartSvg';
import './TeamDirectoryView.css';

interface TeamDirectoryViewProps {
  workspaceId: string;
  profiles: TeamDirectoryProfile[];
  currentActorId?: string;
  onRequestLeave?: () => void;
  workloadMembers: WorkspaceMember[];
  workloadTasks: ProjectTask[];
  workloadSelectedProjectId: string;
  onWorkloadSelectProject(id: string): void;
  workloadSelectedMemberId: string;
  onWorkloadSelectMember(id: string): void;
  workloadLoading: boolean;
  workloadError: string;
  onWorkloadRefresh(): void;
  onOpenWorkloadTask(taskId: string): void;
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

const weekdayLabels = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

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
  currentActorId,
  onRequestLeave,
  workloadMembers,
  workloadTasks,
  workloadSelectedProjectId,
  onWorkloadSelectProject,
  workloadSelectedMemberId,
  onWorkloadSelectMember,
  workloadLoading,
  workloadError,
  onWorkloadRefresh,
  onOpenWorkloadTask,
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
  const [activeView, setActiveView] = useState<'directory' | 'workload'>('directory');

  useEffect(() => {
    setFilters({ workspaceId, query: '' });
    setSelectedId('');

    const syncRoute = () => {
      const route = readDirectoryRoute();
      if (!route || route.workspaceId !== workspaceId) return;
      if (route.kind === 'profile') {
        setSelectedId(route.value);
        setFilters((current) => ({ ...current, workspaceId, team: '' }));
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
  }, [workspaceId]);

  const filteredProfiles = useMemo(
    () => filterDirectoryProfiles(workspaceProfiles, { ...filters, workspaceId }),
    [workspaceProfiles, filters, workspaceId],
  );
  const selectedProfile = workspaceProfiles.find((profile) => profile.id === selectedId);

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
      setPreferenceMessage('Enter a valid IANA timezone, such as Europe/London.');
      return;
    }
    if (!selectedProfile) return;
    if (workingHours.some((hours) => hours.enabled && (!hours.startTime || !hours.endTime))) {
      setPreferenceMessage('Set both hours or mark the day as off.');
      return;
    }
    saveSchedulingPreferences(workspaceId, selectedProfile.id, { timezone, workingHours });
    setPreferenceMessage('Scheduling preferences saved.');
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
    setCopied(false);
    setShareMessage('');
    window.location.hash = makeProfileHref(workspaceId, profile.id).slice(1);
  };

  const copyShareLink = async (href: string) => {
    const shareUrl = new URL(href, window.location.href).toString();
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      setShareMessage('Link copied');
    } catch {
      window.location.hash = href.slice(1);
      setShareMessage('Copy is unavailable. Share the URL in your address bar.');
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
    <section className="directory-page" aria-label="Team directory">
      <header className="directory-heading">
        <div className="directory-heading-icon"><UsersRound size={20} /></div>
        <div className="directory-heading-copy">
          <h2>Team directory</h2>
          <p>{activeView === 'directory'
            ? 'Find a teammate by name, role, skill, team, or location.'
            : '查看每位成员的未完成任务和临近截止任务。'}</p>
          {activeView === 'directory' && (
            <p className="directory-export-scope" id="directory-export-scope">仅导出当前搜索与筛选范围内的成员，不补齐范围外的上级。</p>
          )}
        </div>
        {activeView === 'directory' && (
          <button
            type="button"
            className="directory-export-button"
            disabled={filteredProfiles.length === 0}
            onClick={downloadOrgChartSvg}
            aria-describedby="directory-export-scope"
          >
            <Download size={14} aria-hidden="true" /> 导出 SVG
          </button>
        )}
      </header>

      <div className="directory-view-toggle" role="group" aria-label="团队目录视图">
        <button
          type="button"
          className={activeView === 'directory' ? 'is-active' : ''}
          aria-pressed={activeView === 'directory'}
          onClick={() => setActiveView('directory')}
        >
          成员目录
        </button>
        <button
          type="button"
          className={activeView === 'workload' ? 'is-active' : ''}
          aria-pressed={activeView === 'workload'}
          onClick={() => setActiveView('workload')}
        >
          任务负载
        </button>
      </div>

      {activeView === 'directory' && (
        <div className="directory-layout">
        <aside className="directory-panel directory-search-panel" aria-label="Search directory">
          <label className="directory-search-box">
            <Search size={17} aria-hidden="true" />
            <span className="directory-visually-hidden">Search teammates</span>
            <input
              aria-label="Search teammates"
              placeholder="Name, role, or skill"
              value={filters.query ?? ''}
              onChange={(event) => updateFilter('query', event.target.value)}
            />
          </label>

          <div className="directory-filter-grid">
            <label>
              <span>Team</span>
              <select aria-label="Filter by team" value={filters.team ?? ''} onChange={(event) => updateFilter('team', event.target.value)}>
                <option value="">All teams</option>
                {options.teams.map((team) => <option key={team} value={team}>{team}</option>)}
              </select>
            </label>
            <label>
              <span>Location</span>
              <select aria-label="Filter by location" value={filters.location ?? ''} onChange={(event) => updateFilter('location', event.target.value)}>
                <option value="">All locations</option>
                {options.locations.map((location) => <option key={location} value={location}>{location}</option>)}
              </select>
            </label>
            <label>
              <span>Skill</span>
              <select aria-label="Filter by skill" value={filters.skill ?? ''} onChange={(event) => updateFilter('skill', event.target.value)}>
                <option value="">All skills</option>
                {options.skills.map((skill) => <option key={skill} value={skill}>{skill}</option>)}
              </select>
            </label>
          </div>

          <div className="directory-results-heading">
            <span>People</span>
            <span>{filteredProfiles.length}</span>
          </div>
          <div className="directory-results" role="list" aria-label="Directory results">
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
              <p className="directory-empty-results">No teammates match these filters.</p>
            )}
          </div>
        </aside>

        <div className="directory-detail-column">
          {selectedProfile ? (
            <>
              <section className="directory-panel directory-profile-panel" aria-label={`${selectedProfile.name} profile`}>
                <div className="directory-profile-top">
                  <div className="directory-avatar directory-avatar-large">{initials(selectedProfile.name)}</div>
                  <div className="directory-profile-title">
                    <span className="directory-eyebrow">Employee profile</span>
                    <h3>{selectedProfile.name}</h3>
                    <p>{selectedProfile.role}</p>
                  </div>
                  <button
                    className="directory-icon-action"
                    type="button"
                    aria-label="Copy profile link"
                    title="Copy profile link"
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
                  <h4>Skills</h4>
                  <div className="directory-chips">
                    {selectedProfile.skills.map((skill) => <span className="directory-chip" key={skill}>{skill}</span>)}
                  </div>
                </div>
                <div className="directory-profile-section directory-contact-preferences">
                  <h4>Contact preferences</h4>
                  <p>{selectedProfile.contactPreferences.join(' · ')}</p>
                </div>
                <div className="directory-profile-section directory-scheduling-preferences">
                  <div className="directory-scheduling-heading">
                    <div><Clock3 size={16} /><h4>Scheduling preferences</h4></div>
                    <span>Used to suggest working-hour matches</span>
                  </div>
                  <label className="directory-timezone-field">
                    <span>Timezone</span>
                    <input
                      aria-label="Timezone"
                      value={timezone}
                      onChange={(event) => { setTimezone(event.target.value); setPreferenceMessage(''); }}
                      placeholder="Asia/Shanghai"
                    />
                  </label>
                  <div className="directory-working-hours" aria-label="Weekly working hours">
                    {weekdayLabels.map((day, dayOfWeek) => {
                      const hours = workingHours.find((entry) => entry.dayOfWeek === dayOfWeek)
                        ?? { dayOfWeek, startTime: '09:00', endTime: '17:00', enabled: false };
                      return (
                        <div className="directory-working-day" key={day}>
                          <label className="directory-working-day-name">
                            <input
                              aria-label={`${day} working day`}
                              type="checkbox"
                              checked={hours.enabled}
                              onChange={(event) => updateWorkingHours(dayOfWeek, { enabled: event.target.checked })}
                            />
                            <span>{day}</span>
                          </label>
                          <input
                            aria-label={`${day} workday start`}
                            type="time"
                            value={hours.startTime}
                            disabled={!hours.enabled}
                            onChange={(event) => updateWorkingHours(dayOfWeek, { startTime: event.target.value })}
                          />
                          <span className="directory-hours-separator">to</span>
                          <input
                            aria-label={`${day} workday end`}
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
                      Save scheduling preferences
                    </button>
                    {preferenceMessage && <span className="directory-scheduling-status" role="status">{preferenceMessage}</span>}
                  </div>
                </div>
                <div className="directory-profile-actions">
                  <button className="directory-contact-button" type="button" onClick={() => window.location.href = `mailto:${selectedProfile.email}`}>
                    <Mail size={16} /> Contact teammate
                  </button>
                  {selectedProfile.id === currentActorId && onRequestLeave && (
                    <button className="directory-team-link" type="button" onClick={onRequestLeave}>
                      Request time off
                    </button>
                  )}
                  <a className="directory-team-link" href={teamShareHref} onClick={() => { setFilters({ workspaceId, query: '', team: selectedProfile.team }); setSelectedId(''); }}>
                    <Share2 size={15} /> Share {selectedProfile.team}
                  </a>
                  {shareMessage && <span className="directory-copy-status" role="status">{shareMessage}</span>}
                </div>
              </section>

              <section className="directory-panel directory-chart-panel" aria-label="Organization chart">
                <div className="directory-chart-heading">
                  <div className="directory-chart-title">
                    <Network size={18} />
                    <div><h3>Reporting lines</h3><p>Open any person to navigate the organization.</p></div>
                  </div>
                  <span className="directory-chart-team">{selectedProfile.team}</span>
                </div>

                <div className="directory-chart">
                  {manager ? (
                    <div className="directory-chart-group directory-chart-manager">
                      <span className="directory-chart-label">Manager</span>
                      <button type="button" className="directory-chart-node" onClick={() => openProfile(manager)}>
                        <span className="directory-chart-avatar">{initials(manager.name)}</span>
                        <span><strong>{manager.name}</strong><small>{manager.role}</small></span>
                        <ArrowUpRight size={15} />
                      </button>
                    </div>
                  ) : (
                    <div className="directory-chart-root"><span>Top of organization</span></div>
                  )}

                  {manager && <div className="directory-chart-connector" aria-hidden="true" />}
                  <div className="directory-chart-group directory-chart-current">
                    <span className="directory-chart-label">Selected profile</span>
                    <div className="directory-chart-node is-current" aria-current="true">
                      <span className="directory-chart-avatar">{initials(selectedProfile.name)}</span>
                      <span><strong>{selectedProfile.name}</strong><small>{selectedProfile.role}</small></span>
                      <span className="directory-current-marker">You are here</span>
                    </div>
                  </div>

                  {siblings.length > 0 && (
                    <div className="directory-chart-group">
                      <span className="directory-chart-label">Peers <span>{siblings.length + 1}</span></span>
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
                      <span className="directory-chart-label">Direct reports <span>{directReports.length}</span></span>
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

                  {!manager && siblings.length === 0 && directReports.length === 0 && (
                    <p className="directory-no-relations"><BriefcaseBusiness size={16} /> No reporting relationships are listed for this profile.</p>
                  )}
                </div>
              </section>
            </>
          ) : (
            <section className="directory-panel directory-empty-profile">
              <div className="directory-empty-icon"><UsersRound size={23} /></div>
              <h3>Select a teammate</h3>
              <p>Choose a search result to view their profile and navigate their reporting lines.</p>
            </section>
          )}
        </div>
        </div>
      )}
      {activeView === 'workload' && (
        <AssigneeWorkloadView
          members={workloadMembers}
          tasks={workloadTasks}
          selectedProjectId={workloadSelectedProjectId}
          onSelectProject={onWorkloadSelectProject}
          selectedMemberId={workloadSelectedMemberId}
          onSelectMember={onWorkloadSelectMember}
          loading={workloadLoading}
          error={workloadError}
          onRefresh={onWorkloadRefresh}
          onOpenTask={onOpenWorkloadTask}
        />
      )}
    </section>
  );
};
