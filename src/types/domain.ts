export type FieldType =
  | 'text'
  | 'number'
  | 'currency'
  | 'date'
  | 'select'
  | 'multiselect'
  | 'member'
  | 'subtable'
  | 'attachment';

export interface SelectOption {
  label: string;
  value: string;
}

export interface SubtableColumn {
  key: string;
  label: string;
  type: 'text' | 'number' | 'currency' | 'select';
  required?: boolean;
  min?: number;
  max?: number;
  options?: SelectOption[];
  computedExpr?: string;
}

export interface CrossFieldRule {
  id: string;
  name: string;
  conditionExpr: string;
  errorMessage: string;
  targetFieldKey?: string;
}

export interface FormFieldSchema {
  key: string;
  label: string;
  type: FieldType;
  required?: boolean;
  maxBytes?: number;
  placeholder?: string;
  description?: string;
  defaultValue?: unknown;
  min?: number;
  max?: number;
  pattern?: string;
  options?: SelectOption[];
  visibleWhen?: string;
  computedExpr?: string;
  columns?: SubtableColumn[];
}

export interface FormSchema {
  id: string;
  workspaceId: string;
  code: string;
  title: string;
  description: string;
  version: number;
  updatedAt: string;
  fields: FormFieldSchema[];
  crossFieldRules: CrossFieldRule[];
}

export type FormValues = Record<string, unknown>;

export interface FieldValidationError {
  fieldKey: string;
  label: string;
  message: string;
  rowIndex?: number;
  columnKey?: string;
}

export interface FormEvaluationSnapshot {
  evaluatedValues: FormValues;
  visibleMap: Record<string, boolean>;
  errors: FieldValidationError[];
  valid: boolean;
  formulaTrace: Record<string, { expression: string; result: unknown; error?: string }>;
}

export type WorkflowNodeKind =
  | 'start'
  | 'serial_approval'
  | 'parallel_countersign'
  | 'condition_gateway'
  | 'end';

export type CountersignPolicy = 'unanimous' | 'ratio';

export interface WorkflowConditionBranch {
  id: string;
  label: string;
  expression: string;
  targetNodeId: string;
  priority: number;
}

export interface WorkflowNode {
  id: string;
  name: string;
  kind: WorkflowNodeKind;
  assigneeIds?: string[];
  roleCode?: string;
  countersignPolicy?: CountersignPolicy;
  passRatio?: number;
  nextNodeId?: string;
  branches?: WorkflowConditionBranch[];
  defaultNextNodeId?: string;
  slaHours?: number;
  autoSkipExpr?: string;
  allowReturnToNodeIds?: string[];
}

export interface WorkflowDefinition {
  id: string;
  workspaceId: string;
  formSchemaId: string;
  name: string;
  description: string;
  version: number;
  nodes: WorkflowNode[];
}

export type TicketStatus =
  | 'draft'
  | 'in_review'
  | 'returned'
  | 'approved'
  | 'rejected'
  | 'withdrawn';

export type ApprovalActionType =
  | 'submit'
  | 'approve'
  | 'reject'
  | 'return_to_node'
  | 'delegate'
  | 'resubmit'
  | 'withdraw'
  | 'add_approver'
  | 'cc'
  | 'auto_skip';

export interface NodeVoteRecord {
  actorId: string;
  actorName: string;
  decision: 'approve' | 'reject';
  comment: string;
  actedAt: string;
}

export interface AuditLogEntry {
  id: string;
  ticketId: string;
  workspaceId: string;
  nodeId: string;
  nodeName: string;
  actorId: string;
  actorName: string;
  action: ApprovalActionType;
  comment: string;
  targetNodeId?: string;
  delegateToId?: string;
  createdAt: string;
}

export interface WorkflowTicket {
  id: string;
  workspaceId: string;
  formSchemaId: string;
  formVersion: number;
  workflowId: string;
  workflowSnapshot?: WorkflowDefinition;
  ccMemberIds?: string[];
  title: string;
  applicantId: string;
  applicantName: string;
  status: TicketStatus;
  currentNodeId: string;
  currentAssignees: string[];
  nodeVotes: Record<string, NodeVoteRecord[]>;
  values: FormValues;
  nodeEnteredAt: string;
  slaDeadlineAt?: string;
  isOverdue: boolean;
  createdAt: string;
  updatedAt: string;
  auditLogs: AuditLogEntry[];
}

export type ResourcePermission =
  | 'schema:view'
  | 'schema:edit'
  | 'workflow:manage'
  | 'ticket:submit'
  | 'ticket:approve'
  | 'doc:view'
  | 'doc:edit'
  | 'org:admin';

export interface WorkspaceRole {
  id: string;
  workspaceId: string;
  code: string;
  name: string;
  permissions: ResourcePermission[];
}

export interface DepartmentNode {
  id: string;
  workspaceId: string;
  name: string;
  code: string;
  parentId: string | null;
  children?: DepartmentNode[];
}

export interface WorkspaceMember {
  id: string;
  workspaceId: string;
  departmentId: string;
  managerId?: string;
  name: string;
  title: string;
  email: string;
  roleIds: string[];
}

export type LeaveRequestStatus = 'pending' | 'approved' | 'declined' | 'cancelled';
export type LeaveDayPart = 'full' | 'am' | 'pm';

export interface LeaveRequest {
  id: string;
  workspaceId: string;
  employeeId: string;
  employeeName: string;
  departmentId: string;
  startDate: string;
  endDate: string;
  dayPart?: LeaveDayPart;
  inclusiveDays?: number;
  durationDays?: number;
  note: string;
  status: LeaveRequestStatus;
  managerId?: string;
  managerName?: string;
  assignedManagerId?: string;
  assignedManagerName?: string;
  decisionNote?: string;
  overlappingApproved?: LeaveAvailability[];
  createdAt: string;
  updatedAt: string;
}

export interface LeaveAvailability extends LeaveRequest {
  overlapStartDate: string;
  overlapEndDate: string;
}

export interface Workspace {
  id: string;
  code: string;
  name: string;
  industry: string;
  description: string;
}

export interface KnowledgeDocCard {
  id: string;
  workspaceId: string;
  title: string;
  category: 'policy' | 'guide' | 'template' | 'sla';
  summary: string;
  contentMarkdown: string;
  tags: string[];
  linkedFormSchemaIds: string[];
  linkedWorkflowIds: string[];
  authorName: string;
  updatedAt: string;
}

export interface Meeting {
  id: string;
  workspaceId: string;
  title: string;
  meetingDate: string;
  notes: string;
  createdBy: string;
  createdAt: string;
  updatedAt: string;
  startUtc?: string | null;
  endUtc?: string | null;
  organizerTimeZone?: string | null;
  organizer?: { id?: string; name: string; email: string } | null;
  attendees?: MeetingInvitationAttendee[];
  location?: string;
  description?: string;
  agendaItems?: MeetingAgendaItem[];
  actions?: MeetingAction[];
}

export interface MeetingAgendaItem {
  id: string;
  title: string;
  ownerId: string | null;
  ownerName: string | null;
  estimatedMinutes: number | null;
  position: number;
}

export interface MeetingInvitationAttendee {
  id: string;
  name?: string;
  email?: string;
  timeZone?: string;
  excludedFromScoring?: boolean;
}

export interface MeetingAction {
  id: string;
  workspaceId: string;
  meetingId: string;
  title: string;
  assigneeId: string;
  assigneeName: string;
  dueDate: string;
  sourcePassage: string;
  status: 'open' | 'completed';
  createdAt: string;
  updatedAt: string;
  completedAt: string | null;
}

export interface MeetingActionSuggestion {
  title: string;
  sourcePassage: string;
  assigneeId?: string | null;
  dueDate?: string | null;
}

export interface ProjectTask {
  id: string;
  workspaceId: string;
  meetingId: string;
  title: string;
  assigneeId: string;
  assigneeName: string;
  meetingTitle: string;
  dueDate: string;
  sourcePassage: string;
  status: 'open' | 'completed';
  startDate?: string | null;
  endDate?: string | null;
  checklistItems?: string[];
  taskOrder?: number;
  groupName?: string | null;
  groupId?: string | null;
  dependsOnTaskIds: string[];
  commentCount?: number;
  latestCommentAt?: string | null;
  attachmentCount?: number;
  unreadCommentCount?: number;
  createdAt: string;
  updatedAt: string;
}

export interface TaskComment {
  id: string;
  workspaceId: string;
  taskId: string;
  authorId: string;
  authorName: string;
  content: string;
  createdAt: string;
  updatedAt: string;
}

export interface TaskAttachment {
  id: string;
  workspaceId: string;
  taskId: string;
  fileName: string;
  contentType: string;
  size: number;
  uploaderId: string;
  uploaderName: string;
  createdAt: string;
  downloadUrl: string;
}

export interface ProjectChecklistTemplateTask {
  id?: string;
  templateTaskId?: string;
  title: string;
  sourcePassage: string;
  checklistItems: string[];
  assigneeId: string;
  assigneeName?: string;
  dueDateOffsetDays: number | null;
  dueDate?: string;
  taskOrder: number;
  groupName?: string | null;
  groupId?: string | null;
  dependsOnTaskIds?: string[];
}

export interface ProjectChecklistTemplate {
  id: string;
  workspaceId: string;
  name: string;
  sourceProjectId: string;
  sourceProjectTitle: string;
  taskCount?: number;
  tasks?: ProjectChecklistTemplateTask[];
  createdAt?: string;
  updatedAt?: string;
}

export interface ProjectChecklistTemplatePreview {
  template: Pick<ProjectChecklistTemplate, 'id' | 'name' | 'sourceProjectId' | 'sourceProjectTitle'>;
  tasks: ProjectChecklistTemplateTask[];
}

export type ProjectChecklistTemplateDraftTask = Pick<
  ProjectChecklistTemplateTask,
  | 'title'
  | 'sourcePassage'
  | 'checklistItems'
  | 'assigneeId'
  | 'dueDateOffsetDays'
  | 'groupName'
  | 'groupId'
  | 'dependsOnTaskIds'
> & { id?: string; taskOrder?: number };

export interface ProjectTaskEdits {
  title?: string;
  assigneeId?: string;
  status?: ProjectTask['status'];
  dueDate?: string;
  sourcePassage?: string;
  checklistItems?: string[];
  startDate?: string | null;
  endDate?: string | null;
  dependsOnTaskIds?: string[];
}

export interface TimeEntry {
  id: string;
  workspaceId: string;
  projectId: string;
  projectName: string;
  taskId: string;
  taskTitle: string;
  memberId: string;
  memberName: string;
  date: string;
  durationMinutes: number;
  description: string;
  startedAt: string | null;
  endedAt: string | null;
  status: 'running' | 'completed';
  createdAt: string;
  updatedAt: string;
}
