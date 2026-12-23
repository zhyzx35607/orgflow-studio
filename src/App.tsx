import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Database,
  CalendarDays,
  CalendarClock,
  ClipboardCheck,
  Clock3,
  FileSpreadsheet,
  GitPullRequest,
  Layers,
  ListChecks,
  Network,
  RefreshCw,
  Sparkles,
  UserCheck,
  UsersRound,
} from 'lucide-react';
import { SchemaVersions } from './components/SchemaVersions';
import { FormStudioView } from './components/FormStudioView';
import { WorkflowCenterView } from './components/WorkflowCenterView';
import { WorkspaceDocsView } from './components/WorkspaceDocsView';
import { MeetingActionsView } from './components/MeetingActionsView';
import { MeetingFinderView } from './components/MeetingFinderView';
import { LeaveCalendarView } from './components/LeaveCalendarView';
import { TeamDirectoryView } from './components/TeamDirectoryView';
import { TimeEntriesView } from './components/TimeEntriesView';
import { ProjectTimelineView } from './components/ProjectTimelineView';
import { AssigneeWorkloadView } from './components/AssigneeWorkloadView';
import { WeeklyWorkloadView, WorkloadAssignmentFilter } from './components/WeeklyWorkloadView';
import { PersonalAgendaView } from './components/PersonalAgendaView';
import { TaskDueCalendarView } from './components/TaskDueCalendarView';
import { createTeamDirectoryProfiles } from './data/teamDirectory';
import { hasWorkspacePermission } from './engine/workspaceEngine';
import { defaultGateway, GatewayMode, WorkspaceSnapshot } from './services/gateway';
import { FormSchema, FormValues, LeaveRequest, ProjectTask, TimeEntry, WorkflowDefinition, Workspace } from './types/domain';

type ActiveTab =
  | 'form-studio'
  | 'workflow-center'
  | 'meeting-actions'
  | 'task-calendar'
  | 'project-timeline'
  | 'personal-agenda'
  | 'assignee-workload'
  | 'weekly-workload'
  | 'meeting-finder'
  | 'workspace-docs'
  | 'nl-compiler'
  | 'leave-calendar'
  | 'team-directory'
  | 'time-entries';

function storeGatewayMode(mode: GatewayMode): void {
  try {
    window.localStorage.setItem(GATEWAY_MODE_KEY, mode);
  } catch {
    // Keep the selected mode for this session when browser storage is unavailable.
  }
}

const directoryWorkspaceFromHash = () => {
  const match = window.location.hash.match(/^#directory\/([^/]+)/);
  return match?.[1] ?? null;
};

const leaveCalendarTabFromHash = () =>
  window.location.hash === '#leave-calendar/inbox' ? 'inbox' : 'request';

const GATEWAY_MODE_KEY = 'orgflow_studio_gateway_mode';
const ACTIVE_ACTOR_KEY = 'orgflow_studio_active_actor';

function localDateString(value: Date): string {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}

export const App: React.FC = () => {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [currentWorkspaceId, setCurrentWorkspaceId] = useState<string>(() =>
    directoryWorkspaceFromHash() ?? 'ws_nebula',
  );
  const [snapshot, setSnapshot] = useState<WorkspaceSnapshot | null>(null);
  const [leaveRequests, setLeaveRequests] = useState<LeaveRequest[]>([]);
  const [timeEntryData, setTimeEntryData] = useState<{
    tasks: ProjectTask[];
    entries: TimeEntry[];
  }>({ tasks: [], entries: [] });
  const [workloadTasks, setWorkloadTasks] = useState<ProjectTask[]>([]);
  const [agendaTasks, setAgendaTasks] = useState<ProjectTask[]>([]);
  const [agendaLoading, setAgendaLoading] = useState(false);
  const [agendaError, setAgendaError] = useState('');
  const [taskCalendarTasks, setTaskCalendarTasks] = useState<ProjectTask[]>([]);
  const [taskCalendarLoading, setTaskCalendarLoading] = useState(false);
  const [taskCalendarError, setTaskCalendarError] = useState('');
  const [workloadLoading, setWorkloadLoading] = useState(false);
  const [workloadError, setWorkloadError] = useState('');
  const [workloadRefreshVersion, setWorkloadRefreshVersion] = useState(0);
  const [selectedWorkloadProjectId, setSelectedWorkloadProjectId] = useState('all');
  const [selectedWorkloadMemberId, setSelectedWorkloadMemberId] = useState('all');
  const [workloadAssignmentFilter, setWorkloadAssignmentFilter] = useState<WorkloadAssignmentFilter>('all');
  const [selectedWorkloadWeekDate, setSelectedWorkloadWeekDate] = useState(() => localDateString(new Date()));
  const [activeActorId, setActiveActorId] = useState<string>(() =>
    window.localStorage.getItem(ACTIVE_ACTOR_KEY) ?? 'mem_lin',
  );
  const activeActorIdRef = useRef(activeActorId);
  const [originalTaskFocus, setOriginalTaskFocus] = useState<{ taskId: string; projectId?: string }>({ taskId: '' });
  const [focusedMeetingId, setFocusedMeetingId] = useState('');
  const [returnToWeeklyWorkload, setReturnToWeeklyWorkload] = useState(false);
  const [activeTab, setActiveTab] = useState<ActiveTab>(() =>
    window.location.hash.startsWith('#directory/')
      ? 'team-directory'
      : window.location.hash.startsWith('#leave-calendar')
        ? 'leave-calendar'
        : 'form-studio',
  );
  const [leaveCalendarInitialTab, setLeaveCalendarInitialTab] = useState<'request' | 'inbox'>(() =>
    leaveCalendarTabFromHash(),
  );
  const [gatewayMode, setGatewayMode] = useState<GatewayMode>(() => {
    const savedMode = window.localStorage.getItem(GATEWAY_MODE_KEY);
    const mode: GatewayMode = savedMode === 'fastapi' ? 'fastapi' : 'local';
    defaultGateway.setMode(mode);
    return mode;
  });
  const [backendAvailable, setBackendAvailable] = useState<boolean>(false);
  const [compilerDraft, setCompilerDraft] = useState<any>(null);
  const [compilerError, setCompilerError] = useState<string>('');
  const timeEntryRefreshSequence = useRef(0);

  const refreshWorkspace = useCallback(async (wsId: string) => {
    const wsList = await defaultGateway.listWorkspaces();
    setWorkspaces(wsList);
    const snap = await defaultGateway.getWorkspaceSnapshot(wsId);
    setSnapshot(snap);
    const latestActorId = activeActorIdRef.current;
    const selectedActorId = snap.members.some((member) => member.id === latestActorId)
      ? latestActorId
      : (snap.members[0]?.id ?? '');
    activeActorIdRef.current = selectedActorId;
    setActiveActorId(selectedActorId);
    window.localStorage.setItem(ACTIVE_ACTOR_KEY, selectedActorId);
    const actorRoles = snap.roles.filter((role) =>
      snap.members.find((member) => member.id === selectedActorId)?.roleIds.includes(role.id),
    );
    const isManager = actorRoles.some((role) => role.permissions.includes('ticket:approve') ||
      role.permissions.includes('org:admin'));
    const [visibleRequests, pendingRequests] = await Promise.all([
      defaultGateway.getLeaveRequests(
        wsId,
        selectedActorId || undefined,
        isManager ? selectedActorId || undefined : undefined,
      ),
      isManager && selectedActorId
        ? defaultGateway.getPendingLeaveRequests(wsId, selectedActorId)
        : Promise.resolve([]),
    ]);
    setLeaveRequests(
      [...new Map([...visibleRequests, ...pendingRequests].map((request) => [request.id, request])).values()]
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    );
  }, [activeActorId]);

  const loadLeaveAvailability = useCallback((startDate: string, endDate: string) =>
    defaultGateway.getLeaveAvailability(currentWorkspaceId, startDate, endDate), [currentWorkspaceId]);

  const exportLeaveAvailability = useCallback((startDate: string, endDate: string) =>
    defaultGateway.exportLeaveAvailabilityCsv(currentWorkspaceId, startDate, endDate), [currentWorkspaceId]);

  const exportLeaveCalendar = useCallback((startDate: string, endDate: string, departmentId?: string) =>
    defaultGateway.exportLeaveCalendar(currentWorkspaceId, startDate, endDate, departmentId), [currentWorkspaceId]);

  const refreshTimeEntries = useCallback(async () => {
    if (!activeActorId) return;
    const requestId = ++timeEntryRefreshSequence.current;
    const [tasks, entries] = await Promise.all([
      defaultGateway.listProjectTasks(currentWorkspaceId),
      defaultGateway.listTimeEntries(currentWorkspaceId, activeActorId),
    ]);
    if (requestId !== timeEntryRefreshSequence.current) return;
    setTimeEntryData({ tasks, entries });
  }, [activeActorId, currentWorkspaceId, gatewayMode]);

  useEffect(() => {
    setSelectedWorkloadProjectId('all');
    setSelectedWorkloadMemberId('all');
    setWorkloadAssignmentFilter('all');
  }, [currentWorkspaceId]);

  useEffect(() => {
    if (activeTab !== 'assignee-workload' && activeTab !== 'weekly-workload') return;
    let current = true;
    setWorkloadTasks([]);
    setWorkloadLoading(true);
    setWorkloadError('');
    void defaultGateway.listProjectTasks(currentWorkspaceId).then((tasks) => {
      if (current) setWorkloadTasks(tasks);
    }).catch((error) => {
      if (current) setWorkloadError(error instanceof Error ? error.message : String(error));
    }).finally(() => {
      if (current) setWorkloadLoading(false);
    });
    return () => {
      current = false;
    };
  }, [activeTab, currentWorkspaceId, gatewayMode, workloadRefreshVersion]);

  useEffect(() => {
    if (activeTab !== 'meeting-actions') setReturnToWeeklyWorkload(false);
  }, [activeTab]);

  useEffect(() => {
    if (activeTab !== 'personal-agenda') return;
    let current = true;
    setAgendaTasks([]);
    setAgendaLoading(true);
    setAgendaError('');
    void defaultGateway.listProjectTasks(currentWorkspaceId).then((tasks) => {
      if (current) setAgendaTasks(tasks);
    }).catch((error) => {
      if (current) setAgendaError(error instanceof Error ? error.message : String(error));
    }).finally(() => {
      if (current) setAgendaLoading(false);
    });
    return () => {
      current = false;
    };
  }, [activeTab, activeActorId, currentWorkspaceId, gatewayMode]);

  useEffect(() => {
    if (activeTab !== 'task-calendar') return;
    let current = true;
    setTaskCalendarTasks([]);
    setTaskCalendarLoading(true);
    setTaskCalendarError('');
    void defaultGateway.listProjectTasks(currentWorkspaceId).then((tasks) => {
      if (current) setTaskCalendarTasks(tasks);
    }).catch((error) => {
      if (current) setTaskCalendarError(error instanceof Error ? error.message : String(error));
    }).finally(() => {
      if (current) setTaskCalendarLoading(false);
    });
    return () => {
      current = false;
    };
  }, [activeTab, currentWorkspaceId, gatewayMode]);

  useEffect(() => {
    let mounted = true;
    (async () => {
      const reachable = await defaultGateway.probeBackend();
      if (!mounted) return;
      setBackendAvailable(reachable);
      if (!reachable && defaultGateway.getMode() === 'fastapi') {
        defaultGateway.setMode('local');
        setGatewayMode('local');
        storeGatewayMode('local');
      }
      await refreshWorkspace(currentWorkspaceId);
    })();
    return () => {
      mounted = false;
    };
  }, [currentWorkspaceId, refreshWorkspace]);

  useEffect(() => {
    if ((activeTab === 'time-entries' || activeTab === 'meeting-actions' || activeTab === 'project-timeline') && activeActorId) {
      void refreshTimeEntries().catch((error) => {
        console.error('工时记录加载失败', error);
      });
    }
  }, [activeActorId, activeTab, refreshTimeEntries]);

  useEffect(() => {
    const openFromHash = () => {
      if (window.location.hash.startsWith('#directory/')) {
        setCurrentWorkspaceId(directoryWorkspaceFromHash() ?? 'ws_nebula');
        setActiveTab('team-directory');
        return;
      }
      if (window.location.hash.startsWith('#leave-calendar')) {
        setLeaveCalendarInitialTab(leaveCalendarTabFromHash());
        setActiveTab('leave-calendar');
      }
    };
    window.addEventListener('hashchange', openFromHash);
    return () => window.removeEventListener('hashchange', openFromHash);
  }, []);

  const handleToggleGateway = async (nextMode: GatewayMode) => {
    if (nextMode === 'fastapi') {
      const ok = await defaultGateway.probeBackend();
      setBackendAvailable(ok);
      if (!ok) {
        alert('未检测到本地 FastAPI 服务 (http://127.0.0.1:8000)，已保持浏览器离线网关模式。');
        return;
      }
    }
    defaultGateway.setMode(nextMode);
    setGatewayMode(nextMode);
    storeGatewayMode(nextMode);
    await refreshWorkspace(currentWorkspaceId);
  };

  const handleResetDemo = async () => {
    defaultGateway.setMode('local');
    setGatewayMode('local');
    storeGatewayMode('local');
    defaultGateway.resetLocalDemoData();
    await refreshWorkspace(currentWorkspaceId);
  };

  if (!snapshot) {
    return <div className="loading-screen">正在加载 OrgFlow Studio 工作空间元数据...</div>;
  }

  const currentActor =
    snapshot.members.find((m) => m.id === activeActorId) ?? snapshot.members[0];
  const currentActorRoles = snapshot.roles.filter((role) => currentActor?.roleIds.includes(role.id));
  const currentActorIsOrgAdmin = currentActorRoles.some((role) => role.permissions.includes('org:admin'));
  const currentActorIsManager = currentActorRoles.some((role) =>
    role.permissions.includes('ticket:approve') || role.permissions.includes('org:admin'),
  );
  const directoryProfiles = createTeamDirectoryProfiles(snapshot.members, snapshot.departments);
  const activeSchema = snapshot.schemas[0];
  const activeWorkflow = snapshot.workflows[0];

  const canEditSchema = hasWorkspacePermission(
    currentActor,
    snapshot.roles,
    currentWorkspaceId,
    'schema:edit',
  );
  const canSubmitTicket = hasWorkspacePermission(
    currentActor,
    snapshot.roles,
    currentWorkspaceId,
    'ticket:submit',
  );
  const canApproveTickets = hasWorkspacePermission(
    currentActor,
    snapshot.roles,
    currentWorkspaceId,
    'ticket:approve',
  );
  const canEditDocs = hasWorkspacePermission(
    currentActor,
    snapshot.roles,
    currentWorkspaceId,
    'doc:edit',
  );
  const canEditTaskSchedule = hasWorkspacePermission(
    currentActor,
    snapshot.roles,
    currentWorkspaceId,
    'schema:edit',
  );

  const pendingForActor = snapshot.tickets.filter((t) =>
    t.currentAssignees.includes(currentActor?.id ?? ''),
  ).length;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-block">
          <div className="brand-logo">
            <Layers size={20} />
          </div>
          <div>
            <h1>OrgFlow Studio</h1>
            <span>元数据驱动组织协同与安全 AST 动态表单底座</span>
          </div>
        </div>

        <nav className="main-tabs">
          <button
            type="button"
            className={activeTab === 'project-timeline' ? 'active' : ''}
            onClick={() => setActiveTab('project-timeline')}
          >
            <CalendarDays size={16} /> 项目日历
          </button>
          <button
            type="button"
            className={activeTab === 'task-calendar' ? 'active' : ''}
            onClick={() => setActiveTab('task-calendar')}
          >
            <CalendarDays size={16} /> 任务日历
          </button>
          <button
            type="button"
            className={activeTab === 'personal-agenda' ? 'active' : ''}
            onClick={() => setActiveTab('personal-agenda')}
          >
            <ClipboardCheck size={16} /> 个人今日清单
          </button>
          <button
            type="button"
            className={activeTab === 'assignee-workload' ? 'active' : ''}
            onClick={() => setActiveTab('assignee-workload')}
          >
            <UsersRound size={16} /> 成员任务负载
          </button>
          <button
            type="button"
            className={activeTab === 'weekly-workload' ? 'active' : ''}
            onClick={() => setActiveTab('weekly-workload')}
          >
            <CalendarClock size={16} /> 成员周负载
          </button>
          <button
            type="button"
            className={activeTab === 'form-studio' ? 'active' : ''}
            onClick={() => setActiveTab('form-studio')}
          >
            <FileSpreadsheet size={16} /> Form Studio 设计器
          </button>
          <button
            type="button"
            className={activeTab === 'workflow-center' ? 'active' : ''}
            onClick={() => setActiveTab('workflow-center')}
          >
            <GitPullRequest size={16} /> 多级会签与工单流转
            {pendingForActor > 0 && <span className="nav-count">{pendingForActor}</span>}
          </button>
          <button
            type="button"
            className={activeTab === 'nl-compiler' ? 'active' : ''}
            onClick={() => setActiveTab('nl-compiler')}
          >
            <Sparkles size={16} /> 制度一键编译
          </button>
          <button
            type="button"
            className={activeTab === 'meeting-actions' ? 'active' : ''}
            onClick={() => setActiveTab('meeting-actions')}
          >
            <ListChecks size={16} /> 会议纪要行动项
          </button>
          <button
            type="button"
            className={activeTab === 'meeting-finder' ? 'active' : ''}
            onClick={() => setActiveTab('meeting-finder')}
          >
            <CalendarClock size={16} /> Meeting Finder
          </button>
          <button
            type="button"
            className={activeTab === 'workspace-docs' ? 'active' : ''}
            onClick={() => setActiveTab('workspace-docs')}
          >
            <Network size={16} /> 组织权限与知识卡片
          </button>
          <button
            type="button"
            className={activeTab === 'leave-calendar' ? 'active' : ''}
            onClick={() => {
              setLeaveCalendarInitialTab(currentActorIsManager ? 'inbox' : 'request');
              setActiveTab('leave-calendar');
            }}
          >
            <CalendarDays size={16} /> 休假与团队日历
            {currentActorIsManager && leaveRequests.filter((request) => request.status === 'pending').length > 0 &&
              <span className="nav-count">{leaveRequests.filter((request) => request.status === 'pending').length}</span>}
          </button>
          <button
            type="button"
            className={activeTab === 'team-directory' ? 'active' : ''}
            onClick={() => setActiveTab('team-directory')}
          >
            <UsersRound size={16} /> Team Directory
          </button>
          <button
            type="button"
            className={activeTab === 'time-entries' ? 'active' : ''}
            onClick={() => setActiveTab('time-entries')}
          >
            <Clock3 size={16} /> 项目工时与周报
          </button>
        </nav>

        <div className="context-controls">
          <label className="ctx-select" title="切换多租户组织空间（数据严格隔离）">
            <span>空间:</span>
            <select
              value={currentWorkspaceId}
              onChange={(e) => setCurrentWorkspaceId(e.target.value)}
            >
              {workspaces.map((ws) => (
                <option key={ws.id} value={ws.id}>
                  {ws.name}
                </option>
              ))}
            </select>
          </label>

          <label className="ctx-select" title="切换当前登录成员角色视角">
            <UserCheck size={14} />
            <select
              aria-label="当前成员"
              value={currentActor?.id ?? ''}
              onChange={(e) => {
                activeActorIdRef.current = e.target.value;
                setActiveActorId(e.target.value);
                window.localStorage.setItem(ACTIVE_ACTOR_KEY, e.target.value);
              }}
            >
              {snapshot.members.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} · {m.title}
                </option>
              ))}
            </select>
          </label>

          <div className="gateway-switch">
            <Database size={14} />
            <select
              value={gatewayMode}
              onChange={(e) => handleToggleGateway(e.target.value as GatewayMode)}
            >
              <option value="local">离线 LocalStorage 网关</option>
              <option value="fastapi">
                FastAPI 后端网关 {backendAvailable ? '(在线)' : '(未启动)'}
              </option>
            </select>
            {gatewayMode === 'local' && (
              <button
                type="button"
                className="icon-btn"
                title="重置演示种子数据"
                onClick={handleResetDemo}
              >
                <RefreshCw size={14} />
              </button>
            )}
          </div>
        </div>
      </header>

      <main className="workspace-main">
        {activeTab === 'form-studio' && activeSchema && <>
          <SchemaVersions
            key={`${currentWorkspaceId}:${activeSchema.id}:${activeSchema.version}`}
            schema={activeSchema}
            canEdit={canEditSchema}
            load={() => defaultGateway.schemaVersions(currentWorkspaceId, activeSchema.id)}
            restore={async (version) => {
              await defaultGateway.rollbackSchema(currentWorkspaceId, activeSchema.id, version);
              await refreshWorkspace(currentWorkspaceId);
            }}
          />
          <FormStudioView
            schema={activeSchema}
            members={snapshot.members}
            canEditSchema={canEditSchema}
            canSubmitTicket={canSubmitTicket}
            onSaveSchema={async (next: FormSchema) => {
              await defaultGateway.saveFormSchema(currentWorkspaceId, next);
              await refreshWorkspace(currentWorkspaceId);
            }}
            onLaunchTicket={async (title: string, values: FormValues) => {
              if (!activeWorkflow || !currentActor) return;
              await defaultGateway.submitTicket({
                workspaceId: currentWorkspaceId,
                formSchemaId: activeSchema.id,
                workflowId: activeWorkflow.id,
                applicantId: currentActor.id,
                title,
                values,
              });
              await refreshWorkspace(currentWorkspaceId);
              setActiveTab('workflow-center');
            }}
          />
        </>}

        {activeTab === 'workflow-center' && currentActor && (
          <WorkflowCenterView
            workflows={snapshot.workflows}
            tickets={snapshot.tickets}
            members={snapshot.members}
            currentActor={currentActor}
            canApproveTickets={canApproveTickets}
            onActOnTicket={async (params) => {
              await defaultGateway.actOnTicket({
                workspaceId: currentWorkspaceId,
                actorId: currentActor.id,
                ...params,
              });
              await refreshWorkspace(currentWorkspaceId);
            }}
            onSaveWorkflow={async (wf: WorkflowDefinition) => {
              await defaultGateway.saveWorkflow(currentWorkspaceId, wf);
              await refreshWorkspace(currentWorkspaceId);
            }}
          />
        )}

        {activeTab === 'nl-compiler' && <section className="panel"><h2>制度文本编译为表单与流程</h2><textarea id="policy-input" rows={6} defaultValue="采购超过 5 万需财务和法务 2/3 并行会签，独家来源必须上传说明，折扣不得高于 30%"/><button className="btn btn-primary" onClick={async()=>{const text=(document.getElementById('policy-input') as HTMLTextAreaElement).value;try{const result=await defaultGateway.compilePolicy(currentWorkspaceId,text);setCompilerDraft(result);setCompilerError('')}catch(error){setCompilerError(String(error))}}}>编译并运行八条边界工单</button>{compilerError&&<p role="alert">{compilerError}</p>}{compilerDraft&&<><p>静态检查、公式依赖图、流程 DAG 与边界试跑通过。</p><pre className="snapshot-json">{JSON.stringify(compilerDraft,null,2)}</pre><button className="btn btn-outline" onClick={async()=>{const schema=await defaultGateway.saveFormSchema(currentWorkspaceId,compilerDraft.schema);await defaultGateway.saveWorkflow(currentWorkspaceId,{...compilerDraft.workflow,formSchemaId:schema.id});await refreshWorkspace(currentWorkspaceId);setActiveTab('form-studio')}}>发布为本地 Schema 与流程</button></>}</section>}
        {activeTab === 'workspace-docs' && currentActor && (
          <WorkspaceDocsView
            workspaceId={currentWorkspaceId}
            departments={snapshot.departments}
            roles={snapshot.roles}
            members={snapshot.members}
            schemas={snapshot.schemas}
            docs={snapshot.docs}
            currentActor={currentActor}
            canEditDocs={canEditDocs}
            onCreateDoc={async (card) => {
              await defaultGateway.createDocCard(currentWorkspaceId, card);
              await refreshWorkspace(currentWorkspaceId);
            }}
          />
        )}
        {activeTab === 'meeting-actions' && currentActor && (
          <>
            {returnToWeeklyWorkload && <button
              type="button"
              className="btn btn-outline"
              onClick={() => setActiveTab('weekly-workload')}
            >
              返回成员周负载查看最新统计
            </button>}
            <MeetingActionsView
              key={`${currentWorkspaceId}:${currentActor.id}`}
              workspaceId={currentWorkspaceId}
              members={snapshot.members}
              currentActor={currentActor}
              canEditTaskSchedule={canEditTaskSchedule}
              initialFocusedTaskId={originalTaskFocus.taskId}
              initialFocusedProjectId={originalTaskFocus.projectId}
              initialFocusedMeetingId={focusedMeetingId}
              timeEntries={timeEntryData.entries}
              onStartTimeEntry={async (taskId) => {
                await defaultGateway.startTimeEntry(currentWorkspaceId, currentActor.id, taskId);
              }}
              onStopTimeEntry={async (entryId, description) => {
                await defaultGateway.stopTimeEntry(currentWorkspaceId, currentActor.id, entryId, description);
              }}
              onCreateTimeEntry={async (input) => {
                await defaultGateway.createManualTimeEntry(currentWorkspaceId, currentActor.id, input);
              }}
              onUpdateTimeEntry={async (entryId, input) => {
                await defaultGateway.updateTimeEntry(currentWorkspaceId, currentActor.id, entryId, input);
              }}
              onDeleteTimeEntry={async (entryId) => {
                await defaultGateway.deleteTimeEntry(currentWorkspaceId, currentActor.id, entryId);
              }}
              onRefreshTimeEntries={refreshTimeEntries}
            />
          </>
        )}
        {activeTab === 'project-timeline' && currentActor && (
          <ProjectTimelineView
            key={`${currentWorkspaceId}:${currentActor.id}:${gatewayMode}`}
            workspaceId={currentWorkspaceId}
            members={snapshot.members}
            currentActor={currentActor}
            canEdit={canEditTaskSchedule}
            timeEntries={timeEntryData.entries}
            onStartTimeEntry={async (taskId) => {
              await defaultGateway.startTimeEntry(currentWorkspaceId, currentActor.id, taskId);
            }}
            onStopTimeEntry={async (entryId, description) => {
              await defaultGateway.stopTimeEntry(currentWorkspaceId, currentActor.id, entryId, description);
            }}
            onCreateTimeEntry={async (input) => {
              await defaultGateway.createManualTimeEntry(currentWorkspaceId, currentActor.id, input);
            }}
            onUpdateTimeEntry={async (entryId, input) => {
              await defaultGateway.updateTimeEntry(currentWorkspaceId, currentActor.id, entryId, input);
            }}
            onDeleteTimeEntry={async (entryId) => {
              await defaultGateway.deleteTimeEntry(currentWorkspaceId, currentActor.id, entryId);
            }}
            onRefreshTimeEntries={refreshTimeEntries}
            onOpenOriginalTask={(taskId) => {
              setFocusedMeetingId('');
              setOriginalTaskFocus({ taskId });
              setActiveTab('meeting-actions');
            }}
            onOpenProject={(meetingId) => {
              setOriginalTaskFocus({ taskId: '' });
              setFocusedMeetingId(meetingId);
              setActiveTab('meeting-actions');
            }}
          />
        )}
        {activeTab === 'task-calendar' && (
          <TaskDueCalendarView
            tasks={taskCalendarTasks}
            loading={taskCalendarLoading}
            error={taskCalendarError}
            onOpenTask={(taskId) => {
              setFocusedMeetingId('');
              setOriginalTaskFocus({ taskId });
              setActiveTab('meeting-actions');
            }}
          />
        )}
        {activeTab === 'personal-agenda' && currentActor && (
          <PersonalAgendaView
            tasks={agendaTasks}
            currentActorId={currentActor.id}
            loading={agendaLoading}
            error={agendaError}
            onComplete={async (task) => {
              await defaultGateway.updateProjectTask(currentWorkspaceId, task.id, currentActor.id, { status: 'completed' });
              setAgendaTasks(await defaultGateway.listProjectTasks(currentWorkspaceId));
            }}
            onReschedule={async (task, dueDate) => {
              await defaultGateway.updateProjectTask(currentWorkspaceId, task.id, currentActor.id, { dueDate });
              setAgendaTasks(await defaultGateway.listProjectTasks(currentWorkspaceId));
            }}
            onOpenProject={(_projectId, taskId) => {
              setOriginalTaskFocus({ taskId, projectId: _projectId });
              setActiveTab('meeting-actions');
            }}
          />
        )}
        {activeTab === 'assignee-workload' && (
          <AssigneeWorkloadView
            members={snapshot.members}
            tasks={workloadTasks}
            selectedProjectId={selectedWorkloadProjectId}
            onSelectProject={setSelectedWorkloadProjectId}
            selectedMemberId={selectedWorkloadMemberId}
            onSelectMember={(memberId) => setSelectedWorkloadMemberId(memberId || 'all')}
            loading={workloadLoading}
            error={workloadError}
            onRefresh={() => setWorkloadRefreshVersion((version) => version + 1)}
            onOpenTask={(taskId) => {
              setOriginalTaskFocus({ taskId });
              setActiveTab('meeting-actions');
            }}
          />
        )}
        {activeTab === 'weekly-workload' && (
          <WeeklyWorkloadView
            members={snapshot.members}
            tasks={workloadTasks}
            anchorDate={selectedWorkloadWeekDate}
            onChangeAnchorDate={setSelectedWorkloadWeekDate}
            selectedProjectId={selectedWorkloadProjectId}
            onSelectProject={setSelectedWorkloadProjectId}
            assignmentFilter={workloadAssignmentFilter}
            onSelectAssignmentFilter={setWorkloadAssignmentFilter}
            selectedMemberId={selectedWorkloadMemberId}
            onSelectMember={setSelectedWorkloadMemberId}
            loading={workloadLoading}
            error={workloadError}
            onRefresh={() => setWorkloadRefreshVersion((version) => version + 1)}
            onOpenTask={(taskId) => {
              setOriginalTaskFocus({ taskId });
              setReturnToWeeklyWorkload(true);
              setActiveTab('meeting-actions');
            }}
          />
        )}
        {activeTab === 'meeting-finder' && currentActor && (
          <MeetingFinderView
            key={currentWorkspaceId}
            workspaceId={currentWorkspaceId}
            profiles={directoryProfiles}
            organizer={currentActor}
          />
        )}
        {activeTab === 'leave-calendar' && currentActor && (
          <LeaveCalendarView
            key={`${currentWorkspaceId}:${currentActor.id}`}
            workspaceId={currentWorkspaceId}
            members={snapshot.members}
            departments={snapshot.departments}
            currentActor={currentActor}
            requests={leaveRequests}
            managers={currentActorIsManager ? [currentActor.id] : []}
            canViewAllPending={currentActorIsOrgAdmin}
            initialTab={leaveCalendarInitialTab}
            onSubmit={async (request) => {
              await defaultGateway.submitLeaveRequest({ workspaceId: currentWorkspaceId, ...request });
              await refreshWorkspace(currentWorkspaceId);
            }}
            onDecide={async (decision) => {
              await defaultGateway.decideLeaveRequest({ workspaceId: currentWorkspaceId, ...decision });
              await refreshWorkspace(currentWorkspaceId);
            }}
            onCancel={async (cancellation) => {
              await defaultGateway.cancelLeaveRequest({ workspaceId: currentWorkspaceId, ...cancellation });
              await refreshWorkspace(currentWorkspaceId);
            }}
            onLoadAvailability={loadLeaveAvailability}
            onExportAvailability={exportLeaveAvailability}
            onExportCalendar={exportLeaveCalendar}
          />
        )}
        {activeTab === 'team-directory' && (
          <TeamDirectoryView
            workspaceId={currentWorkspaceId}
            profiles={directoryProfiles}
            currentActorId={currentActor?.id}
            onRequestLeave={() => {
              setLeaveCalendarInitialTab(currentActorIsManager ? 'inbox' : 'request');
              setActiveTab('leave-calendar');
            }}
          />
        )}
        {activeTab === 'time-entries' && currentActor && (
          <TimeEntriesView
            key={`${currentWorkspaceId}:${currentActor.id}`}
            workspaceId={currentWorkspaceId}
            members={snapshot.members}
            tasks={timeEntryData.tasks}
            entries={timeEntryData.entries}
            onOpenOriginalTask={(taskId) => {
              setOriginalTaskFocus({ taskId });
              setActiveTab('meeting-actions');
            }}
          />
        )}
      </main>
    </div>
  );
};
