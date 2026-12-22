"""
OrgFlow Studio FastAPI Service Entrypoint.
Provides multi-tenant workspace isolation, versioned JSON Schema storage,
AST-validated ticket submission, multi-sign/conditional workflow execution, and audit trails.
"""

from __future__ import annotations

import csv
import io
import json
import mimetypes
import os
import re
import sqlite3
import threading
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from orgflow_studio.task_templates import date_from_offset

from .action_items_ics import render_action_items_ics
from .database import connect_db, init_schema_and_seed, persist_ticket_with_audits
from .expression_engine import (
    SafeExpressionError,
    compile_form,
    evaluate_and_validate_form,
)
from .leave_calendar import render_ics, requests_overlap
from .meeting_action_extractor import (
    MeetingActionExtractionError,
    extract_meeting_actions,
)
from .meeting_finder import FindMeetingPayload, find_meeting_slots
from .meeting_invitation import canonical_utc, decode_json, render_meeting_ics
from .nl_compiler import compile_policy, openai_policy_adapter
from .project_checklist_templates import (
    normalize_checklist_items,
    snapshot_selected_tasks,
)
from .studio_tools import audit_snapshot, schema_diff
from .task_comments_attachments import (
    ATTACHMENT_EXTENSIONS,
    MAX_ATTACHMENT_SIZE,
    attachment_from_row,
    comment_from_row,
    init_task_comments_schema,
    safe_attachment_name,
)
from .time_entries import (
    create_manual_time_entry,
    delete_time_entry,
    list_time_entries,
    start_time_entry,
    stop_time_entry,
    summarize_time_entries,
    update_time_entry,
)
from .workflow_service import (
    WorkflowTransitionError,
    apply_ticket_transition,
    build_new_ticket,
    is_ticket_overdue,
    utc_now_iso,
)
from .workflow_verifier import verify_workflow


def _safe_csv_text(value: str) -> str:
    if re.match(r"^[\x00-\x20]*[=+\-@]", value):
        return f"'{value}"
    return value


def _team_leave_calendar_record(request: dict[str, Any]) -> dict[str, Any]:
    visible_fields = (
        "id",
        "workspaceId",
        "employeeId",
        "employeeName",
        "departmentId",
        "dayPart",
        "startDate",
        "endDate",
        "inclusiveDays",
        "durationDays",
        "status",
        "createdAt",
        "updatedAt",
        "overlapStartDate",
        "overlapEndDate",
    )
    return {field: request[field] for field in visible_fields if field in request}


class SubmitTicketPayload(BaseModel):
    formSchemaId: str
    workflowId: str
    applicantId: str
    title: str
    values: dict[str, Any] = Field(default_factory=dict)
    nowIso: str | None = None


class TicketActionPayload(BaseModel):
    actorId: str
    action: str
    comment: str = ""
    targetNodeId: str | None = None
    delegateToId: str | None = None
    updatedValues: dict[str, Any] | None = None
    nowIso: str | None = None


class CreateDocCardPayload(BaseModel):
    title: str
    category: str = "guide"
    summary: str
    contentMarkdown: str
    tags: list[str] = Field(default_factory=list)
    linkedFormSchemaIds: list[str] = Field(default_factory=list)
    linkedWorkflowIds: list[str] = Field(default_factory=list)
    authorName: str


class CreateMeetingPayload(BaseModel):
    title: str = Field(min_length=1)
    meetingDate: date
    notes: str = ""
    createdBy: str
    startUtc: str | None = None
    endUtc: str | None = None
    organizerTimeZone: str | None = None
    attendees: list[dict[str, Any]] = Field(default_factory=list)
    location: str = ""
    description: str = ""


class UpdateMeetingPayload(BaseModel):
    title: str = Field(min_length=1)
    meetingDate: date
    notes: str = ""
    startUtc: str | None = None
    endUtc: str | None = None
    organizerTimeZone: str | None = None
    attendees: list[dict[str, Any]] | None = None
    location: str | None = None
    description: str | None = None


class CreateMeetingActionPayload(BaseModel):
    title: str = Field(min_length=1)
    assigneeId: str
    dueDate: date | None = None
    sourcePassage: str = Field(min_length=1)
    actorId: str


class MeetingAgendaItemPayload(BaseModel):
    title: str = Field(min_length=1)
    ownerId: str | None = None
    estimatedMinutes: int | None = Field(default=None, ge=0)


class ReorderMeetingAgendaPayload(BaseModel):
    itemIds: list[str]


class ConfirmProjectTaskPayload(BaseModel):
    title: str = Field(min_length=1)
    assigneeId: str
    dueDate: date
    sourcePassage: str = Field(min_length=1)


class ConfirmMeetingTasksPayload(BaseModel):
    actorId: str
    tasks: list[ConfirmProjectTaskPayload] = Field(min_length=1)


class UpdateMeetingActionPayload(BaseModel):
    actorId: str
    status: Literal["open", "completed"]


class UpdateProjectTaskSchedulePayload(BaseModel):
    actorId: str
    title: str | None = Field(default=None, min_length=1)
    assigneeId: str | None = None
    status: Literal["open", "completed"] | None = None
    dueDate: date | None = None
    sourcePassage: str | None = None
    checklistItems: list[str] | None = None
    dependsOnTaskIds: list[str] | None = None
    groupName: str | None = None
    startDate: date | None = None
    endDate: date | None = None


class TaskCommentPayload(BaseModel):
    actorId: str = Field(min_length=1)
    content: str = Field(min_length=1, max_length=10_000)


class TaskActorPayload(BaseModel):
    actorId: str = Field(min_length=1)


class SaveProjectChecklistTemplatePayload(BaseModel):
    actorId: str
    name: str = Field(min_length=1, max_length=100)
    projectId: str
    taskIds: list[str] = Field(min_length=1)


class ProjectChecklistTemplateTaskEditPayload(BaseModel):
    id: str
    title: str = Field(min_length=1)
    sourcePassage: str | None = None
    checklistItems: list[str] | None = None
    assigneeId: str
    dueDateOffsetDays: int | None = None
    groupName: str | None = None
    dependsOnTaskIds: list[str] | None = None


class ProjectChecklistTemplateTaskPayload(BaseModel):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    sourcePassage: str = ""
    checklistItems: list[str] = Field(default_factory=list)
    assigneeId: str = ""
    dueDateOffsetDays: int | None = None
    taskOrder: int = Field(ge=1)
    groupName: str | None = None
    dependsOnTaskIds: list[str] | None = None


class UpdateProjectChecklistTemplatePayload(BaseModel):
    actorId: str
    name: str = Field(min_length=1, max_length=100)
    tasks: list[ProjectChecklistTemplateTaskPayload] = Field(min_length=1)


class CopyProjectChecklistTemplatePayload(BaseModel):
    actorId: str
    name: str | None = Field(default=None, max_length=100)


class ProjectChecklistTemplateApplyPayload(BaseModel):
    actorId: str
    projectStartDate: date
    tasks: list[ProjectChecklistTemplateTaskEditPayload] = Field(min_length=1)


class ApplyProjectChecklistTemplatePayload(ProjectChecklistTemplateApplyPayload):
    projectId: str


class CreateManualTimeEntryPayload(BaseModel):
    actorId: str
    taskId: str
    date: date
    durationMinutes: int = Field(ge=1, le=1440)
    description: str


class StartTimeEntryPayload(BaseModel):
    actorId: str
    taskId: str


class StopTimeEntryPayload(BaseModel):
    actorId: str
    description: str


class UpdateTimeEntryPayload(BaseModel):
    actorId: str
    date: date
    durationMinutes: int = Field(ge=1, le=1440)
    description: str


class CreateLeaveRequestPayload(BaseModel):
    employeeId: str
    startDate: date
    endDate: date
    dayPart: Literal["full", "am", "pm"] = "full"
    note: str = ""


class LeaveDecisionPayload(BaseModel):
    managerId: str
    decision: Literal["approved", "declined"]
    decisionNote: str


def meeting_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "workspaceId": row["workspace_id"],
        "title": row["title"],
        "meetingDate": row["meeting_date"],
        "notes": row["notes"],
        "createdBy": row["created_by"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "startUtc": canonical_utc(row["start_utc"]),
        "endUtc": canonical_utc(row["end_utc"]),
        "organizerTimeZone": row["organizer_timezone"],
        "organizer": decode_json(row["organizer_json"], None),
        "attendees": decode_json(row["attendees_json"], []),
        "location": row["location"] or "",
        "description": row["description"] or "",
    }


def meeting_action_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "workspaceId": row["workspace_id"],
        "meetingId": row["meeting_id"],
        "title": row["title"],
        "assigneeId": row["assignee_id"],
        "assigneeName": row["assignee_name"],
        "dueDate": row["due_date"],
        "sourcePassage": row["source_passage"],
        "status": row["status"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "completedAt": row["completed_at"],
    }


def meeting_agenda_item_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "ownerId": row["owner_id"],
        "ownerName": row["owner_name"] or "",
        "estimatedMinutes": row["estimated_minutes"],
        "position": row["position"],
    }


def project_task_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "workspaceId": row["workspace_id"],
        "title": row["title"],
        "assigneeId": row["assignee_id"],
        "assigneeName": row["assignee_name"],
        "dueDate": row["due_date"] or "",
        "startDate": row["start_date"],
        "endDate": row["end_date"],
        "meetingId": row["meeting_id"],
        "meetingTitle": row["meeting_title"],
        "sourcePassage": row["source_passage"],
        "checklistItems": normalize_checklist_items(json.loads(row["checklist_items_json"] or "[]")),
        "dependsOnTaskIds": json.loads(row["dependency_ids_json"] or "[]"),
        "groupName": row["group_name"] or "",
        "taskOrder": row["task_order"],
        "status": row["status"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def project_checklist_template_from_row(
    row: sqlite3.Row,
) -> dict[str, Any]:
    tasks = json.loads(row["tasks_json"])
    normalized_tasks = []
    for index, task in enumerate(tasks, start=1):
        task_id = task.get("id") or task.get("templateTaskId") or f"task_{index}"
        normalized_tasks.append({
            "id": task_id,
            "templateTaskId": task_id,
            "title": task["title"],
            "sourcePassage": task.get("sourcePassage", ""),
            "checklistItems": normalize_checklist_items(task.get("checklistItems")),
            "assigneeId": task.get("assigneeId", ""),
            "assigneeName": task.get("assigneeName", ""),
            "dueDateOffsetDays": task.get("dueDateOffsetDays"),
            "taskOrder": task.get("taskOrder", index),
            "groupName": task.get("groupName", ""),
            "dependsOnTaskIds": task.get("dependsOnTaskIds", []),
        })
    return {
        "id": row["id"],
        "workspaceId": row["workspace_id"],
        "name": row["name"],
        "description": row["description"],
        "sourceProjectId": row["source_project_id"] or "",
        "sourceProjectTitle": row["source_project_title"] or "",
        "tasks": normalized_tasks,
        "taskCount": len(normalized_tasks),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def checklist_template_tasks_for_selection(
    template: dict[str, Any],
    requested_tasks: list[ProjectChecklistTemplateTaskEditPayload],
    project_start_date: date,
    ws_id: str,
    db: sqlite3.Connection,
) -> list[dict[str, Any]]:
    """Validate user edits against a template snapshot and resolve project dates."""
    source_tasks = template["tasks"]
    source_by_id = {task["id"]: task for task in source_tasks}
    requested_ids = [task.id for task in requested_tasks]
    if not requested_ids:
        raise HTTPException(status_code=422, detail="至少保留一项任务才能创建项目。")
    if len(requested_ids) != len(set(requested_ids)):
        raise HTTPException(status_code=422, detail="请勿重复选择同一项模板任务。")
    if not set(requested_ids).issubset(source_by_id):
        raise HTTPException(status_code=422, detail="所选任务必须属于当前模板。")

    prepared = []
    for draft in requested_tasks:
        original = source_by_id[draft.id]
        title = draft.title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="任务名称不能为空。")
        assignee = db.execute(
            "SELECT id, name FROM members WHERE id = ? AND workspace_id = ?",
            (draft.assigneeId, ws_id),
        ).fetchone() if draft.assigneeId else None
        if draft.assigneeId and not assignee:
            raise HTTPException(status_code=422, detail="负责人必须属于当前工作空间。")
        due_date = date_from_offset(project_start_date, draft.dueDateOffsetDays)
        prepared.append({
            **original,
            "title": title,
            "sourcePassage": (
                draft.sourcePassage
                if draft.sourcePassage is not None
                else original.get("sourcePassage", "")
            ),
            "checklistItems": normalize_checklist_items(
                draft.checklistItems
                if draft.checklistItems is not None
                else original.get("checklistItems")
            ),
            "assigneeId": assignee["id"] if assignee else "",
            "assigneeName": assignee["name"] if assignee else "",
            "dueDateOffsetDays": draft.dueDateOffsetDays,
            "groupName": draft.groupName if draft.groupName is not None else original.get("groupName", ""),
            "dependsOnTaskIds": [
                dependency_id for dependency_id in (
                    draft.dependsOnTaskIds
                    if draft.dependsOnTaskIds is not None
                    else original.get("dependsOnTaskIds", [])
                )
                if dependency_id in requested_ids and dependency_id != draft.id
            ],
            "dueDate": due_date.isoformat() if due_date else "",
        })
    return sorted(prepared, key=lambda task: task["taskOrder"])


def validate_template_task_dependencies(tasks: list[dict[str, Any]]) -> None:
    task_ids = {task["id"] for task in tasks}
    dependencies_by_task: dict[str, list[str]] = {}
    for task in tasks:
        task_id = task["id"]
        dependency_ids = task.get("dependsOnTaskIds") or []
        if len(dependency_ids) != len(set(dependency_ids)):
            raise HTTPException(status_code=422, detail="请勿重复选择同一项模板前置任务。")
        if task_id in dependency_ids:
            raise HTTPException(status_code=422, detail="模板任务不能以前置自身。")
        if any(dependency_id not in task_ids for dependency_id in dependency_ids):
            raise HTTPException(status_code=422, detail="前置任务必须属于当前模板。")
        dependencies_by_task[task_id] = dependency_ids

    states: dict[str, int] = {}

    def has_cycle(task_id: str) -> bool:
        state = states.get(task_id, 0)
        if state == 1:
            return True
        if state == 2:
            return False
        states[task_id] = 1
        if any(has_cycle(dependency_id) for dependency_id in dependencies_by_task[task_id]):
            return True
        states[task_id] = 2
        return False

    if any(has_cycle(task_id) for task_id in dependencies_by_task):
        raise HTTPException(status_code=422, detail="模板任务前置关系不能形成循环。")


def project_tasks_for_workspace(
    workspace_id: str,
    db: sqlite3.Connection,
) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT task.*, meeting.title AS meeting_title
        FROM project_tasks AS task
        LEFT JOIN meetings AS meeting
          ON meeting.id = task.meeting_id AND meeting.workspace_id = task.workspace_id
        WHERE task.workspace_id = ?
        ORDER BY task.task_order, task.created_at, task.id
        """,
        (workspace_id,),
    ).fetchall()
    return [project_task_from_row(row) for row in rows]


def create_app(db_path: str | None = None) -> FastAPI:
    bootstrap_conn = connect_db(db_path)
    init_schema_and_seed(bootstrap_conn)
    init_task_comments_schema(bootstrap_conn)
    if db_path == ":memory:":
        memory_conn = bootstrap_conn
        memory_lock = threading.Lock()

        def get_conn():
            with memory_lock:
                yield memory_conn
    else:
        bootstrap_conn.close()

        def get_conn():
            request_conn = connect_db(db_path)
            try:
                yield request_conn
            finally:
                request_conn.close()

    app = FastAPI(
        title="OrgFlow Studio API",
        version="1.0.0",
        description="Metadata-driven organizational collaboration & dynamic form workflow engine",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def ensure_workspace(ws_id: str, db: sqlite3.Connection) -> dict[str, Any]:
        row = db.execute("SELECT * FROM workspaces WHERE id = ?", (ws_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Workspace '{ws_id}' not found")
        return dict(row)

    def get_member_in_workspace(member_id: str, ws_id: str, db: sqlite3.Connection) -> dict[str, Any]:
        row = db.execute(
            "SELECT * FROM members WHERE id = ? AND workspace_id = ?",
            (member_id, ws_id),
        ).fetchone()
        if not row:
            raise HTTPException(
                status_code=403,
                detail=f"Member '{member_id}' does not belong to workspace '{ws_id}'",
            )
        return {
            "id": row["id"],
            "workspaceId": row["workspace_id"],
            "departmentId": row["department_id"],
            "name": row["name"],
            "title": row["title"],
            "email": row["email"],
            "roleIds": json.loads(row["role_ids_json"]),
            "managerId": row["manager_id"],
        }

    def verify_permission(
        actor_id: str | None,
        ws_id: str,
        required_perm: str,
        db: sqlite3.Connection,
    ) -> None:
        if not actor_id:
            return
        member = get_member_in_workspace(actor_id, ws_id, db)
        role_rows = db.execute(
            "SELECT id, permissions_json FROM roles WHERE workspace_id = ?",
            (ws_id,),
        ).fetchall()
        perm_map = {r["id"]: set(json.loads(r["permissions_json"])) for r in role_rows}
        granted: set[str] = set()
        for rid in member["roleIds"]:
            granted |= perm_map.get(rid, set())
        if "org:admin" not in granted and required_perm not in granted:
            raise HTTPException(
                status_code=403,
                detail=f"Actor '{actor_id}' lacks required permission '{required_perm}'",
            )

    def manager_leave_scope(
        manager_id: str,
        ws_id: str,
        db: sqlite3.Connection,
    ) -> tuple[set[str], dict[str, str], dict[str, str | None]]:
        verify_permission(manager_id, ws_id, "ticket:approve", db)
        manager = get_member_in_workspace(manager_id, ws_id, db)
        role_rows = db.execute(
            "SELECT id, permissions_json FROM roles WHERE workspace_id = ?",
            (ws_id,),
        ).fetchall()
        permissions = {
            permission
            for role in role_rows
            if role["id"] in manager["roleIds"]
            for permission in json.loads(role["permissions_json"])
        }
        member_rows = db.execute(
            "SELECT id, name, manager_id FROM members WHERE workspace_id = ?",
            (ws_id,),
        ).fetchall()
        member_names = {row["id"]: row["name"] for row in member_rows}
        member_managers = {row["id"]: row["manager_id"] for row in member_rows}
        report_ids = (
            set(member_names)
            if "org:admin" in permissions
            else {member_id for member_id, assigned in member_managers.items() if assigned == manager_id}
        )
        return report_ids, member_names, member_managers

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "orgflow-studio-backend"}

    @app.get("/api/workspaces")
    def list_workspaces(db: sqlite3.Connection = Depends(get_conn)) -> list[dict[str, Any]]:
        rows = db.execute("SELECT * FROM workspaces ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    @app.get("/api/workspaces/{ws_id}/snapshot")
    def workspace_snapshot(ws_id: str, db: sqlite3.Connection = Depends(get_conn)) -> dict[str, Any]:
        workspace = ensure_workspace(ws_id, db)

        depts = [
            {
                "id": r["id"],
                "workspaceId": r["workspace_id"],
                "name": r["name"],
                "code": r["code"],
                "parentId": r["parent_id"],
            }
            for r in db.execute("SELECT * FROM departments WHERE workspace_id = ?", (ws_id,)).fetchall()
        ]

        roles = [
            {
                "id": r["id"],
                "workspaceId": r["workspace_id"],
                "code": r["code"],
                "name": r["name"],
                "permissions": json.loads(r["permissions_json"]),
            }
            for r in db.execute("SELECT * FROM roles WHERE workspace_id = ?", (ws_id,)).fetchall()
        ]

        members = [
            {
                "id": r["id"],
                "workspaceId": r["workspace_id"],
                "departmentId": r["department_id"],
                "name": r["name"],
                "title": r["title"],
                "email": r["email"],
                "roleIds": json.loads(r["role_ids_json"]),
                "managerId": r["manager_id"],
            }
            for r in db.execute("SELECT * FROM members WHERE workspace_id = ?", (ws_id,)).fetchall()
        ]

        schemas = [
            json.loads(r["payload_json"])
            for r in db.execute("SELECT payload_json FROM form_schemas WHERE workspace_id = ?", (ws_id,)).fetchall()
        ]

        workflows = [
            json.loads(r["payload_json"])
            for r in db.execute("SELECT payload_json FROM workflows WHERE workspace_id = ?", (ws_id,)).fetchall()
        ]

        tickets = []
        for r in db.execute(
            "SELECT payload_json FROM tickets WHERE workspace_id = ? ORDER BY updated_at DESC",
            (ws_id,),
        ).fetchall():
            t = json.loads(r["payload_json"])
            t["isOverdue"] = is_ticket_overdue(t)
            tickets.append(t)

        docs = [
            json.loads(r["payload_json"])
            for r in db.execute(
                "SELECT payload_json FROM knowledge_docs WHERE workspace_id = ? ORDER BY updated_at DESC",
                (ws_id,),
            ).fetchall()
        ]

        return {
            "workspace": workspace,
            "departments": depts,
            "roles": roles,
            "members": members,
            "schemas": schemas,
            "workflows": workflows,
            "tickets": tickets,
            "docs": docs,
        }

    @app.post("/api/workspaces/{ws_id}/compile-policy")
    def compile_policy_route(ws_id: str, payload: dict[str, Any],
                             db: sqlite3.Connection = Depends(get_conn)):
        ensure_workspace(ws_id, db)
        try:
            adapter = openai_policy_adapter if os.environ.get("ORGFLOW_LLM_BASE_URL") else None
            return compile_policy(payload.get("text"), workspace_id=ws_id, llm=adapter)
        except (ValueError, SafeExpressionError) as exc:
            raise HTTPException(422, detail=str(exc)) from exc

    @app.post("/api/workspaces/{ws_id}/schemas")
    def save_schema(
        ws_id: str,
        payload: dict[str, Any],
        x_actor_id: str | None = Header(default=None),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        verify_permission(x_actor_id, ws_id, "schema:edit", db)

        try:
            compile_form(payload)
        except SafeExpressionError as exc:
            raise HTTPException(422, detail=str(exc)) from exc
        db.execute("BEGIN IMMEDIATE")
        schema_id = payload.get("id") or f"schema_{uuid.uuid4().hex[:8]}"
        cur_row = db.execute(
            "SELECT version FROM form_schemas WHERE id = ? AND workspace_id = ?",
            (schema_id, ws_id),
        ).fetchone()
        next_version = (cur_row["version"] + 1) if cur_row else 1
        now = utc_now_iso()

        saved_schema = {
            **payload,
            "id": schema_id,
            "workspaceId": ws_id,
            "version": next_version,
            "updatedAt": now,
        }
        serialized = json.dumps(saved_schema, ensure_ascii=False)
        db.execute(
            """
            INSERT INTO form_schemas (id, workspace_id, version, payload_json, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(id, workspace_id) DO UPDATE SET
                version = excluded.version,
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (schema_id, ws_id, next_version, serialized, now),
        )
        db.execute(
            "INSERT INTO form_schema_versions VALUES (?, ?, ?, ?, ?)",
            (schema_id, ws_id, next_version, serialized, now),
        )
        db.commit()
        versions = db.execute("SELECT version FROM form_schema_versions WHERE schema_id=? AND workspace_id=? ORDER BY version DESC", (schema_id, ws_id)).fetchall()
        for stale in versions[50:]:
            db.execute("DELETE FROM form_schema_versions WHERE schema_id=? AND workspace_id=? AND version=?", (schema_id, ws_id, stale["version"]))
        return saved_schema

    @app.get("/api/workspaces/{ws_id}/schemas/{schema_id}/versions")
    def list_schema_versions(
        ws_id: str,
        schema_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        rows = db.execute(
            """
            SELECT version, saved_at, payload_json
            FROM form_schema_versions
            WHERE workspace_id = ? AND schema_id = ?
            ORDER BY version DESC
            """,
            (ws_id, schema_id),
        ).fetchall()
        return [
            {"version": r["version"], "savedAt": r["saved_at"], "schema": json.loads(r["payload_json"])}
            for r in rows
        ]

    def schema_version(ws_id, schema_id, version, db):
        row = db.execute(
            "SELECT payload_json FROM form_schema_versions WHERE workspace_id=? AND schema_id=? AND version=?",
            (ws_id, schema_id, version),
        ).fetchone()
        if not row:
            raise HTTPException(404, detail="Schema version not found")
        return json.loads(row["payload_json"])

    @app.get("/api/workspaces/{ws_id}/schemas/{schema_id}/diff")
    def compare_schemas(ws_id: str, schema_id: str, before: int, after: int,
                        db: sqlite3.Connection = Depends(get_conn)):
        return schema_diff(schema_version(ws_id, schema_id, before, db), schema_version(ws_id, schema_id, after, db))

    @app.post("/api/workspaces/{ws_id}/schemas/{schema_id}/rollback/{version}")
    def rollback_schema(ws_id: str, schema_id: str, version: int,
                        x_actor_id: str | None = Header(default=None), db: sqlite3.Connection = Depends(get_conn)):
        return save_schema(ws_id, schema_version(ws_id, schema_id, version, db), x_actor_id, db)

    @app.get("/api/workspaces/{ws_id}/tickets/{ticket_id}/snapshot")
    def export_snapshot(ws_id: str, ticket_id: str, format: str = "json",
                        db: sqlite3.Connection = Depends(get_conn)):
        row = db.execute("SELECT payload_json FROM tickets WHERE workspace_id=? AND id=?", (ws_id, ticket_id)).fetchone()
        if not row:
            raise HTTPException(404, detail="Ticket not found in workspace")
        try:
            body, mime = audit_snapshot(json.loads(row["payload_json"]), format)
        except ValueError as exc:
            raise HTTPException(422, detail=str(exc)) from exc
        return Response(body, media_type=mime)

    @app.post("/api/workspaces/{ws_id}/workflows")
    def save_workflow(
        ws_id: str,
        payload: dict[str, Any],
        x_actor_id: str | None = Header(default=None),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        verify_permission(x_actor_id, ws_id, "workflow:manage", db)

        errors = verify_workflow(payload)
        if errors:
            raise HTTPException(status_code=422, detail={"workflowErrors": errors})
        for node in payload["nodes"]:
            if node["kind"] in ("serial_approval", "parallel_countersign"):
                for member_id in node["assigneeIds"]:
                    get_member_in_workspace(member_id, ws_id, db)

        db.execute("BEGIN IMMEDIATE")
        wf_id = payload.get("id") or f"wf_{uuid.uuid4().hex[:8]}"
        cur_row = db.execute(
            "SELECT version FROM workflows WHERE id = ? AND workspace_id = ?",
            (wf_id, ws_id),
        ).fetchone()
        next_version = (cur_row["version"] + 1) if cur_row else 1
        saved = {**payload, "id": wf_id, "workspaceId": ws_id, "version": next_version}
        db.execute(
            """
            INSERT INTO workflows (id, workspace_id, version, payload_json)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id, workspace_id) DO UPDATE SET
                version = excluded.version,
                payload_json = excluded.payload_json
            """,
            (wf_id, ws_id, next_version, json.dumps(saved, ensure_ascii=False)),
        )
        db.commit()
        return saved

    @app.post("/api/workspaces/{ws_id}/tickets", status_code=201)
    def create_ticket(
        ws_id: str,
        body: SubmitTicketPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        applicant = get_member_in_workspace(body.applicantId, ws_id, db)
        verify_permission(body.applicantId, ws_id, "ticket:submit", db)

        sc_row = db.execute(
            "SELECT payload_json FROM form_schemas WHERE id = ? AND workspace_id = ?",
            (body.formSchemaId, ws_id),
        ).fetchone()
        wf_row = db.execute(
            "SELECT payload_json FROM workflows WHERE id = ? AND workspace_id = ?",
            (body.workflowId, ws_id),
        ).fetchone()
        if not sc_row or not wf_row:
            raise HTTPException(status_code=404, detail="Form schema or workflow not found in workspace")

        schema = json.loads(sc_row["payload_json"])
        workflow = json.loads(wf_row["payload_json"])
        if workflow.get("formSchemaId") != schema["id"]:
            raise HTTPException(422, detail="Workflow is linked to a different schema")

        try:
            evaluated_vals, errors = evaluate_and_validate_form(schema, body.values)
        except SafeExpressionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if errors:
            raise HTTPException(status_code=422, detail={"validationErrors": errors})

        try:
            ticket = build_new_ticket(
                workspace_id=ws_id,
                form_schema_id=schema["id"],
                form_version=schema["version"],
                workflow=workflow,
                title=body.title,
                applicant=applicant,
                values=evaluated_vals,
                now_iso=body.nowIso,
            )
        except WorkflowTransitionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        ticket["schemaSnapshot"] = schema
        persist_ticket_with_audits(db, ticket)
        db.commit()
        return ticket

    @app.post("/api/workspaces/{ws_id}/tickets/{ticket_id}/actions")
    def act_on_ticket(
        ws_id: str,
        ticket_id: str,
        body: TicketActionPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        db.execute("BEGIN IMMEDIATE")
        t_row = db.execute(
            "SELECT payload_json FROM tickets WHERE id = ? AND workspace_id = ?",
            (ticket_id, ws_id),
        ).fetchone()
        if not t_row:
            raise HTTPException(status_code=404, detail="Ticket not found in workspace")

        ticket = json.loads(t_row["payload_json"])
        actor = get_member_in_workspace(body.actorId, ws_id, db)
        if body.action not in ("resubmit", "withdraw"):
            verify_permission(body.actorId, ws_id, "ticket:approve", db)

        wf_row = db.execute(
            "SELECT payload_json FROM workflows WHERE id = ? AND workspace_id = ?",
            (ticket["workflowId"], ws_id),
        ).fetchone()
        if not wf_row:
            raise HTTPException(status_code=404, detail="Associated workflow not found")
        workflow = ticket.get("workflowSnapshot") or json.loads(wf_row["payload_json"])

        delegate_member = None
        if body.delegateToId:
            delegate_member = get_member_in_workspace(body.delegateToId, ws_id, db)

        updated_vals = body.updatedValues
        if updated_vals is not None and body.action == "resubmit":
            sc_row = db.execute(
                "SELECT payload_json FROM form_schema_versions WHERE schema_id = ? AND workspace_id = ? AND version = ?",
                (ticket["formSchemaId"], ws_id, ticket["formVersion"]),
            ).fetchone()
            if sc_row:
                updated_vals, val_errors = evaluate_and_validate_form(
                    ticket.get("schemaSnapshot") or json.loads(sc_row["payload_json"]), updated_vals
                )
                if val_errors:
                    raise HTTPException(status_code=422, detail={"validationErrors": val_errors})

        try:
            updated_ticket = apply_ticket_transition(
                ticket=ticket,
                workflow=workflow,
                actor=actor,
                action=body.action,
                comment=body.comment,
                target_node_id=body.targetNodeId,
                delegate_to=delegate_member,
                updated_values=updated_vals,
                now_iso=body.nowIso,
            )
        except WorkflowTransitionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        persist_ticket_with_audits(db, updated_ticket)
        db.commit()
        updated_ticket["isOverdue"] = is_ticket_overdue(updated_ticket, body.nowIso)
        return updated_ticket

    @app.get("/api/workspaces/{ws_id}/tickets/{ticket_id}/audits")
    def list_ticket_audits(
        ws_id: str,
        ticket_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        rows = db.execute(
            """
            SELECT payload_json FROM audit_logs
            WHERE workspace_id = ? AND ticket_id = ?
            ORDER BY created_at ASC
            """,
            (ws_id, ticket_id),
        ).fetchall()
        if not rows:
            raise HTTPException(status_code=404, detail="No audit logs found for ticket in workspace")
        return [json.loads(r["payload_json"]) for r in rows]

    def meeting_actions_for_meeting(
        ws_id: str,
        meeting_id: str,
        db: sqlite3.Connection,
    ) -> list[dict[str, Any]]:
        rows = db.execute(
            """
            SELECT * FROM meeting_actions
            WHERE workspace_id = ? AND meeting_id = ?
            ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, due_date, created_at
            """,
            (ws_id, meeting_id),
        ).fetchall()
        return [meeting_action_from_row(row) for row in rows]

    def meeting_agenda_items_for_meeting(
        ws_id: str,
        meeting_id: str,
        db: sqlite3.Connection,
    ) -> list[dict[str, Any]]:
        rows = db.execute(
            """
            SELECT * FROM meeting_agenda_items
            WHERE workspace_id = ? AND meeting_id = ?
            ORDER BY position, id
            """,
            (ws_id, meeting_id),
        ).fetchall()
        return [meeting_agenda_item_from_row(row) for row in rows]

    def meeting_with_actions(
        ws_id: str,
        meeting_id: str,
        db: sqlite3.Connection,
    ) -> dict[str, Any]:
        row = db.execute(
            "SELECT * FROM meetings WHERE workspace_id = ? AND id = ?",
            (ws_id, meeting_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="在当前工作空间中找不到这份会议纪要。")
        return {
            **meeting_from_row(row),
            "actions": meeting_actions_for_meeting(ws_id, meeting_id, db),
            "agendaItems": meeting_agenda_items_for_meeting(ws_id, meeting_id, db),
        }

    def normalize_meeting_invitation(
        ws_id: str,
        organizer: dict[str, Any],
        start_utc: str | None,
        end_utc: str | None,
        organizer_timezone: str | None,
        attendees: list[dict[str, Any]],
        db: sqlite3.Connection,
    ) -> tuple[str | None, str | None, str | None, list[dict[str, Any]]]:
        if bool(start_utc) != bool(end_utc):
            raise HTTPException(status_code=422, detail="会议起止时间必须同时提供。")
        try:
            start = canonical_utc(start_utc)
            end = canonical_utc(end_utc)
        except (TypeError, ValueError, OverflowError) as exc:
            raise HTTPException(status_code=422, detail="会议起止时间必须为有效 ISO 日期时间。") from exc
        if start and end and datetime.fromisoformat(end.replace("Z", "+00:00")) <= datetime.fromisoformat(start.replace("Z", "+00:00")):
            raise HTTPException(status_code=422, detail="会议结束时间必须晚于开始时间。")
        if start and not organizer_timezone:
            raise HTTPException(status_code=422, detail="确认会议时段时必须提供组织者 IANA 时区。")
        if organizer_timezone:
            try:
                ZoneInfo(organizer_timezone)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise HTTPException(status_code=422, detail="请提供有效的 IANA 组织者时区。") from exc

        normalized_attendees = []
        seen_ids: set[str] = set()
        for attendee in attendees:
            member_id = str(attendee.get("id") or "")
            if not member_id:
                raise HTTPException(status_code=422, detail="每位会议参与者都必须包含成员 ID。")
            if member_id in seen_ids:
                raise HTTPException(status_code=422, detail="会议参与者不能重复。")
            seen_ids.add(member_id)
            member = get_member_in_workspace(member_id, ws_id, db)
            timezone = attendee.get("timeZone") or attendee.get("timezone") or "UTC"
            try:
                ZoneInfo(timezone)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise HTTPException(status_code=422, detail=f"请提供 {member['name']} 的有效 IANA 时区。") from exc
            normalized_attendees.append({
                "id": member["id"],
                "name": member["name"],
                "email": member["email"],
                "timeZone": timezone,
                "excludedFromScoring": bool(attendee.get("excludedFromScoring", False)),
            })
        return start, end, organizer_timezone, normalized_attendees

    def project_tasks_for_workspace(
        ws_id: str,
        db: sqlite3.Connection,
        actor_id: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = db.execute(
            """
            SELECT tasks.*, meetings.title AS meeting_title,
                (SELECT COUNT(*) FROM task_comments AS comments
                 WHERE comments.workspace_id = tasks.workspace_id AND comments.task_id = tasks.id)
                    AS comment_count,
                (SELECT MAX(comments.updated_at) FROM task_comments AS comments
                 WHERE comments.workspace_id = tasks.workspace_id AND comments.task_id = tasks.id)
                    AS latest_comment_at,
                (SELECT COUNT(*) FROM task_attachments AS attachments
                 WHERE attachments.workspace_id = tasks.workspace_id AND attachments.task_id = tasks.id)
                    AS attachment_count,
                (SELECT COUNT(*) FROM task_comments AS comments
                 WHERE comments.workspace_id = tasks.workspace_id AND comments.task_id = tasks.id
                   AND (reads.last_read_at IS NULL OR comments.created_at > reads.last_read_at))
                    AS unread_comment_count
            FROM project_tasks AS tasks
            JOIN meetings ON meetings.id = tasks.meeting_id
                AND meetings.workspace_id = tasks.workspace_id
            LEFT JOIN task_comment_reads AS reads
                ON reads.workspace_id = tasks.workspace_id AND reads.task_id = tasks.id
                AND reads.member_id = ?
            WHERE tasks.workspace_id = ?
            ORDER BY CASE tasks.status WHEN 'open' THEN 0 ELSE 1 END,
                tasks.due_date, tasks.created_at
            """,
            (actor_id or "", ws_id),
        ).fetchall()
        tasks = [project_task_from_row(row) for row in rows]
        for task, row in zip(tasks, rows):
            task["commentCount"] = row["comment_count"]
            task["latestCommentAt"] = row["latest_comment_at"]
            task["attachmentCount"] = row["attachment_count"]
            task["unreadCommentCount"] = row["unread_comment_count"] if actor_id else 0
        return tasks

    def time_entry_result(action: Any) -> Any:
        try:
            return action()
        except ValueError as exc:
            message = str(exc)
            if "未找到" in message:
                status_code = 404
            elif "只能" in message:
                status_code = 403
            elif "先停止" in message or "已经停止" in message or "已停止" in message:
                status_code = 409
            else:
                status_code = 422
            raise HTTPException(status_code=status_code, detail=message) from exc

    @app.get("/api/workspaces/{ws_id}/time-entries")
    def get_time_entries(
        ws_id: str,
        actor_id: str = Query(alias="actorId"),
        member_id: str | None = Query(default=None, alias="memberId"),
        project_id: str | None = Query(default=None, alias="projectId"),
        start_date: date | None = Query(default=None, alias="startDate"),
        end_date: date | None = Query(default=None, alias="endDate"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(actor_id, ws_id, db)
        if member_id:
            get_member_in_workspace(member_id, ws_id, db)
        if project_id and not db.execute(
            "SELECT 1 FROM meetings WHERE id = ? AND workspace_id = ?",
            (project_id, ws_id),
        ).fetchone():
            raise HTTPException(status_code=404, detail="当前工作空间中找不到此项目")
        if start_date and end_date and start_date > end_date:
            raise HTTPException(status_code=422, detail="开始日期须早于或等于结束日期")
        return time_entry_result(lambda: list_time_entries(
            db, ws_id, member_id,
            start_date.isoformat() if start_date else None,
            end_date.isoformat() if end_date else None,
            project_id,
        ))

    def time_entry_report(
        ws_id: str,
        actor_id: str,
        member_id: str | None,
        project_id: str | None,
        start_date: date | None,
        end_date: date | None,
        db: sqlite3.Connection,
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(actor_id, ws_id, db)
        if member_id:
            get_member_in_workspace(member_id, ws_id, db)
        if project_id and not db.execute(
            "SELECT 1 FROM meetings WHERE id = ? AND workspace_id = ?",
            (project_id, ws_id),
        ).fetchone():
            raise HTTPException(status_code=404, detail="当前工作空间中找不到此项目")
        if start_date and end_date and start_date > end_date:
            raise HTTPException(status_code=422, detail="开始日期须早于或等于结束日期")
        return time_entry_result(lambda: summarize_time_entries(
            db,
            ws_id,
            member_id,
            start_date.isoformat() if start_date else None,
            end_date.isoformat() if end_date else None,
            project_id,
        ))

    @app.get("/api/workspaces/{ws_id}/time-entries/report")
    def get_time_entry_report(
        ws_id: str,
        actor_id: str = Query(alias="actorId"),
        member_id: str | None = Query(default=None, alias="memberId"),
        project_id: str | None = Query(default=None, alias="projectId"),
        start_date: date | None = Query(default=None, alias="startDate"),
        end_date: date | None = Query(default=None, alias="endDate"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        return time_entry_report(ws_id, actor_id, member_id, project_id, start_date, end_date, db)

    @app.get("/api/workspaces/{ws_id}/time-entries/report.csv")
    def download_time_entry_report(
        ws_id: str,
        actor_id: str = Query(alias="actorId"),
        member_id: str | None = Query(default=None, alias="memberId"),
        project_id: str | None = Query(default=None, alias="projectId"),
        start_date: date | None = Query(default=None, alias="startDate"),
        end_date: date | None = Query(default=None, alias="endDate"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        report = time_entry_report(ws_id, actor_id, member_id, project_id, start_date, end_date, db)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(("项目", "项目ID", "成员", "成员ID", "任务", "任务ID", "记录数", "实际用时（分钟）", "实际用时（小时）"))
        for group in report["groups"]:
            writer.writerow((
                _safe_csv_text(group["projectName"]), _safe_csv_text(group["projectId"]),
                _safe_csv_text(group["memberName"]), _safe_csv_text(group["memberId"]),
                _safe_csv_text(group["taskTitle"]), _safe_csv_text(group["taskId"]),
                group["recordCount"], group["durationMinutes"],
                f'{group["durationMinutes"] / 60:.2f}',
            ))
        writer.writerow(("合计", "", "", "", "", "", report["totalRecords"], report["totalMinutes"], f'{report["totalMinutes"] / 60:.2f}'))
        body = "\ufeff" + output.getvalue()
        return Response(
            content=body,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="project-time-report.csv"'},
        )

    @app.post("/api/workspaces/{ws_id}/time-entries", status_code=201)
    def add_manual_time_entry(
        ws_id: str,
        body: CreateManualTimeEntryPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        return time_entry_result(lambda: create_manual_time_entry(
            db, ws_id, body.actorId, body.taskId, body.date.isoformat(),
            body.durationMinutes, body.description,
        ))

    @app.post("/api/workspaces/{ws_id}/time-entries/start", status_code=201)
    def begin_time_entry(
        ws_id: str,
        body: StartTimeEntryPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        return time_entry_result(lambda: start_time_entry(db, ws_id, body.actorId, body.taskId))

    @app.post("/api/workspaces/{ws_id}/time-entries/{entry_id}/stop")
    def finish_time_entry(
        ws_id: str,
        entry_id: str,
        body: StopTimeEntryPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        return time_entry_result(lambda: stop_time_entry(
            db, ws_id, body.actorId, entry_id, body.description,
        ))

    @app.put("/api/workspaces/{ws_id}/time-entries/{entry_id}")
    def edit_time_entry(
        ws_id: str,
        entry_id: str,
        body: UpdateTimeEntryPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        return time_entry_result(lambda: update_time_entry(
            db, ws_id, body.actorId, entry_id, body.date.isoformat(),
            body.durationMinutes, body.description,
        ))

    @app.delete("/api/workspaces/{ws_id}/time-entries/{entry_id}", status_code=204)
    def remove_time_entry(
        ws_id: str,
        entry_id: str,
        actor_id: str = Query(alias="actorId"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(actor_id, ws_id, db)
        time_entry_result(lambda: delete_time_entry(db, ws_id, actor_id, entry_id))
        return Response(status_code=204)

    @app.get("/api/workspaces/{ws_id}/meetings")
    def list_meetings(
        ws_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        rows = db.execute(
            "SELECT * FROM meetings WHERE workspace_id = ? ORDER BY meeting_date DESC, created_at DESC",
            (ws_id,),
        ).fetchall()
        return [
            {
                **meeting_from_row(row),
                "actions": meeting_actions_for_meeting(ws_id, row["id"], db),
                "agendaItems": meeting_agenda_items_for_meeting(ws_id, row["id"], db),
            }
            for row in rows
        ]

    @app.post("/api/workspaces/{ws_id}/meetings", status_code=201)
    def create_meeting(
        ws_id: str,
        body: CreateMeetingPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        organizer = get_member_in_workspace(body.createdBy, ws_id, db)
        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="会议标题不能为空。")
        start_utc, end_utc, organizer_timezone, attendees = normalize_meeting_invitation(
            ws_id,
            organizer,
            body.startUtc,
            body.endUtc,
            body.organizerTimeZone,
            body.attendees,
            db,
        )
        now = utc_now_iso()
        meeting_id = f"meeting_{uuid.uuid4().hex[:12]}"
        db.execute(
            """
            INSERT INTO meetings
                (id, workspace_id, title, meeting_date, notes, created_by, created_at, updated_at,
                 start_utc, end_utc, organizer_timezone, organizer_json, attendees_json, location, description)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                meeting_id,
                ws_id,
                title,
                body.meetingDate.isoformat(),
                body.notes,
                body.createdBy,
                now,
                now,
                start_utc,
                end_utc,
                organizer_timezone,
                json.dumps({"id": organizer["id"], "name": organizer["name"], "email": organizer["email"]}, ensure_ascii=False),
                json.dumps(attendees, ensure_ascii=False),
                body.location,
                body.description,
            ),
        )
        db.commit()
        return meeting_with_actions(ws_id, meeting_id, db)

    @app.get("/api/workspaces/{ws_id}/meetings/{meeting_id}")
    def get_meeting(
        ws_id: str,
        meeting_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        return meeting_with_actions(ws_id, meeting_id, db)

    @app.get("/api/workspaces/{ws_id}/meetings/{meeting_id}/agenda-items")
    def list_meeting_agenda_items(
        ws_id: str,
        meeting_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        meeting_with_actions(ws_id, meeting_id, db)
        return meeting_agenda_items_for_meeting(ws_id, meeting_id, db)

    @app.post(
        "/api/workspaces/{ws_id}/meetings/{meeting_id}/agenda-items",
        status_code=201,
    )
    def create_meeting_agenda_item(
        ws_id: str,
        meeting_id: str,
        body: MeetingAgendaItemPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        meeting_with_actions(ws_id, meeting_id, db)
        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="议题标题不能为空。")

        owner = get_member_in_workspace(body.ownerId, ws_id, db) if body.ownerId else None
        position_row = db.execute(
            """
            SELECT COALESCE(MAX(position), -1) + 1 AS next_position
            FROM meeting_agenda_items
            WHERE workspace_id = ? AND meeting_id = ?
            """,
            (ws_id, meeting_id),
        ).fetchone()
        now = utc_now_iso()
        item_id = f"agenda_{uuid.uuid4().hex[:12]}"
        db.execute(
            """
            INSERT INTO meeting_agenda_items
                (id, workspace_id, meeting_id, title, owner_id, owner_name,
                 estimated_minutes, position, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item_id,
                ws_id,
                meeting_id,
                title,
                owner["id"] if owner else None,
                owner["name"] if owner else "",
                body.estimatedMinutes,
                position_row["next_position"],
                now,
                now,
            ),
        )
        db.commit()
        row = db.execute(
            "SELECT * FROM meeting_agenda_items WHERE workspace_id = ? AND meeting_id = ? AND id = ?",
            (ws_id, meeting_id, item_id),
        ).fetchone()
        return meeting_agenda_item_from_row(row)

    @app.put("/api/workspaces/{ws_id}/meetings/{meeting_id}/agenda-items/reorder")
    def reorder_meeting_agenda_items(
        ws_id: str,
        meeting_id: str,
        body: ReorderMeetingAgendaPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        meeting_with_actions(ws_id, meeting_id, db)
        db.execute("BEGIN IMMEDIATE")
        try:
            current_items = meeting_agenda_items_for_meeting(ws_id, meeting_id, db)
            current_ids = [item["id"] for item in current_items]
            if len(body.itemIds) != len(set(body.itemIds)) or set(body.itemIds) != set(current_ids):
                raise HTTPException(
                    status_code=422,
                    detail="排序列表必须完整且仅包含当前会议的议题。",
                )
            for position, item_id in enumerate(body.itemIds):
                db.execute(
                    """
                    UPDATE meeting_agenda_items
                    SET position = ?, updated_at = ?
                    WHERE workspace_id = ? AND meeting_id = ? AND id = ?
                    """,
                    (position, utc_now_iso(), ws_id, meeting_id, item_id),
                )
            db.commit()
        except HTTPException:
            db.rollback()
            raise
        except Exception:
            db.rollback()
            raise
        return meeting_agenda_items_for_meeting(ws_id, meeting_id, db)

    @app.put("/api/workspaces/{ws_id}/meetings/{meeting_id}/agenda-items/{item_id}")
    def update_meeting_agenda_item(
        ws_id: str,
        meeting_id: str,
        item_id: str,
        body: MeetingAgendaItemPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        meeting_with_actions(ws_id, meeting_id, db)
        existing = db.execute(
            """
            SELECT id FROM meeting_agenda_items
            WHERE workspace_id = ? AND meeting_id = ? AND id = ?
            """,
            (ws_id, meeting_id, item_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="在当前会议中找不到这项议题。")

        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="议题标题不能为空。")
        owner = get_member_in_workspace(body.ownerId, ws_id, db) if body.ownerId else None
        db.execute(
            """
            UPDATE meeting_agenda_items
            SET title = ?, owner_id = ?, owner_name = ?, estimated_minutes = ?, updated_at = ?
            WHERE workspace_id = ? AND meeting_id = ? AND id = ?
            """,
            (
                title,
                owner["id"] if owner else None,
                owner["name"] if owner else "",
                body.estimatedMinutes,
                utc_now_iso(),
                ws_id,
                meeting_id,
                item_id,
            ),
        )
        db.commit()
        row = db.execute(
            "SELECT * FROM meeting_agenda_items WHERE workspace_id = ? AND meeting_id = ? AND id = ?",
            (ws_id, meeting_id, item_id),
        ).fetchone()
        return meeting_agenda_item_from_row(row)

    @app.delete(
        "/api/workspaces/{ws_id}/meetings/{meeting_id}/agenda-items/{item_id}",
        status_code=204,
    )
    def delete_meeting_agenda_item(
        ws_id: str,
        meeting_id: str,
        item_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        ensure_workspace(ws_id, db)
        meeting_with_actions(ws_id, meeting_id, db)
        cursor = db.execute(
            """
            DELETE FROM meeting_agenda_items
            WHERE workspace_id = ? AND meeting_id = ? AND id = ?
            """,
            (ws_id, meeting_id, item_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="在当前会议中找不到这项议题。")
        db.commit()
        return Response(status_code=204)

    @app.post("/api/workspaces/{ws_id}/meetings/find")
    def find_meetings(
        ws_id: str,
        body: FindMeetingPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        attendees = []
        for attendee in body.attendees:
            member = get_member_in_workspace(attendee.id, ws_id, db)
            attendees.append(attendee.model_copy(update={"name": member["name"]}))
        return find_meeting_slots(body.model_copy(update={"attendees": attendees}))

    @app.put("/api/workspaces/{ws_id}/meetings/{meeting_id}")
    def update_meeting(
        ws_id: str,
        meeting_id: str,
        body: UpdateMeetingPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        current = db.execute(
            "SELECT * FROM meetings WHERE workspace_id = ? AND id = ?",
            (ws_id, meeting_id),
        ).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="在当前工作空间中找不到这份会议纪要。")
        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="会议标题不能为空。")
        fields_set = body.model_fields_set
        current_meeting = meeting_from_row(current)
        organizer = get_member_in_workspace(current_meeting["createdBy"], ws_id, db)
        start_utc = body.startUtc if "startUtc" in fields_set else current_meeting["startUtc"]
        end_utc = body.endUtc if "endUtc" in fields_set else current_meeting["endUtc"]
        organizer_timezone = (
            body.organizerTimeZone
            if "organizerTimeZone" in fields_set
            else current_meeting["organizerTimeZone"]
        )
        attendees_input = body.attendees if "attendees" in fields_set and body.attendees is not None else current_meeting["attendees"]
        start_utc, end_utc, organizer_timezone, attendees = normalize_meeting_invitation(
            ws_id, organizer, start_utc, end_utc, organizer_timezone, attendees_input, db
        )
        location = body.location if "location" in fields_set and body.location is not None else current_meeting["location"]
        description = body.description if "description" in fields_set and body.description is not None else current_meeting["description"]
        db.execute(
            """
            UPDATE meetings
            SET title = ?, meeting_date = ?, notes = ?, updated_at = ?, start_utc = ?, end_utc = ?,
                organizer_timezone = ?, organizer_json = ?, attendees_json = ?, location = ?, description = ?
            WHERE workspace_id = ? AND id = ?
            """,
            (
                title,
                body.meetingDate.isoformat(),
                body.notes,
                utc_now_iso(),
                start_utc,
                end_utc,
                organizer_timezone,
                json.dumps({"id": organizer["id"], "name": organizer["name"], "email": organizer["email"]}, ensure_ascii=False),
                json.dumps(attendees, ensure_ascii=False),
                location,
                description,
                ws_id,
                meeting_id,
            ),
        )
        db.commit()
        return meeting_with_actions(ws_id, meeting_id, db)

    @app.post("/api/workspaces/{ws_id}/meetings/{meeting_id}/actions", status_code=201)
    def create_meeting_action(
        ws_id: str,
        meeting_id: str,
        body: CreateMeetingActionPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        meeting = db.execute(
            "SELECT id, notes FROM meetings WHERE workspace_id = ? AND id = ?",
            (ws_id, meeting_id),
        ).fetchone()
        if not meeting:
            raise HTTPException(status_code=404, detail="在当前工作空间中找不到这份会议纪要。")
        get_member_in_workspace(body.actorId, ws_id, db)
        assignee = get_member_in_workspace(body.assigneeId, ws_id, db)
        title = body.title.strip()
        passage = body.sourcePassage.strip()
        if not title or not passage:
            raise HTTPException(status_code=422, detail="行动项标题和纪要原文不能为空。")
        if passage not in meeting["notes"]:
            raise HTTPException(status_code=422, detail="行动项原文必须来自这份会议纪要。")

        now = utc_now_iso()
        action_id = f"meeting_action_{uuid.uuid4().hex[:12]}"
        db.execute(
            """
            INSERT INTO meeting_actions
                (id, workspace_id, meeting_id, title, assignee_id, assignee_name,
                 due_date, source_passage, status, created_at, updated_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, NULL)
            """,
            (
                action_id,
                ws_id,
                meeting_id,
                title,
                assignee["id"],
                assignee["name"],
                body.dueDate.isoformat() if body.dueDate else None,
                passage,
                now,
                now,
            ),
        )
        db.commit()
        row = db.execute(
            "SELECT * FROM meeting_actions WHERE workspace_id = ? AND id = ?",
            (ws_id, action_id),
        ).fetchone()
        return meeting_action_from_row(row)

    @app.post("/api/workspaces/{ws_id}/meetings/{meeting_id}/extract-actions")
    def extract_actions_from_meeting(
        ws_id: str,
        meeting_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        meeting = db.execute(
            "SELECT meeting_date, notes FROM meetings WHERE workspace_id = ? AND id = ?",
            (ws_id, meeting_id),
        ).fetchone()
        if not meeting:
            raise HTTPException(status_code=404, detail="在当前工作空间中找不到这份会议纪要。")
        members = [
            {"id": row["id"], "name": row["name"]}
            for row in db.execute(
                "SELECT id, name FROM members WHERE workspace_id = ? ORDER BY name",
                (ws_id,),
            ).fetchall()
        ]
        try:
            return extract_meeting_actions(
                meeting["notes"], date.fromisoformat(meeting["meeting_date"]), members
            )
        except MeetingActionExtractionError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail="调用语言模型失败，请检查模型配置。") from exc

    @app.post("/api/workspaces/{ws_id}/meetings/{meeting_id}/tasks", status_code=201)
    def confirm_meeting_tasks(
        ws_id: str,
        meeting_id: str,
        body: ConfirmMeetingTasksPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        meeting = db.execute(
            "SELECT id, notes FROM meetings WHERE workspace_id = ? AND id = ?",
            (ws_id, meeting_id),
        ).fetchone()
        if not meeting:
            raise HTTPException(status_code=404, detail="在当前工作空间中找不到这份会议纪要。")
        get_member_in_workspace(body.actorId, ws_id, db)

        confirmed = []
        for task in body.tasks:
            title = task.title.strip()
            passage = task.sourcePassage.strip()
            if not title or not passage:
                raise HTTPException(status_code=422, detail="任务标题和纪要原文不能为空。")
            if passage not in meeting["notes"]:
                raise HTTPException(status_code=422, detail="行动项原文必须来自这份会议纪要。")
            assignee = get_member_in_workspace(task.assigneeId, ws_id, db)
            confirmed.append((title, passage, task.dueDate.isoformat(), assignee))

        now = utc_now_iso()
        created_ids = []
        db.execute("BEGIN IMMEDIATE")
        current_order = db.execute(
            """
            SELECT COALESCE(MAX(task_order), 0)
            FROM project_tasks
            WHERE workspace_id = ? AND meeting_id = ?
            """,
            (ws_id, meeting_id),
        ).fetchone()[0]
        for task_index, (title, passage, due_date, assignee) in enumerate(confirmed, start=1):
            task_id = f"task_{uuid.uuid4().hex[:12]}"
            db.execute(
                """
                INSERT INTO project_tasks
                    (id, workspace_id, meeting_id, title, assignee_id, assignee_name,
                     due_date, start_date, end_date, source_passage, task_order,
                     status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, 'open', ?, ?)
                """,
                (
                    task_id, ws_id, meeting_id, title, assignee["id"], assignee["name"],
                    due_date, passage, current_order + task_index, now, now,
                ),
            )
            created_ids.append(task_id)
        db.commit()

        created_by_id = {
            task["id"]: task
            for task in project_tasks_for_workspace(ws_id, db)
            if task["id"] in created_ids
        }
        created = [created_by_id[task_id] for task_id in created_ids]
        return {"created": created}

    @app.get("/api/workspaces/{ws_id}/project-checklist-templates")
    def list_project_checklist_templates(
        ws_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        rows = db.execute(
            """
            SELECT template.*, project.title AS source_project_title
            FROM project_checklist_templates AS template
            LEFT JOIN meetings AS project
              ON project.id = template.source_project_id
             AND project.workspace_id = template.workspace_id
            WHERE template.workspace_id = ?
            ORDER BY template.created_at DESC, template.id
            """,
            (ws_id,),
        ).fetchall()
        return [project_checklist_template_from_row(row) for row in rows]

    @app.post("/api/workspaces/{ws_id}/project-checklist-templates", status_code=201)
    def save_project_checklist_template(
        ws_id: str,
        body: SaveProjectChecklistTemplatePayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        verify_permission(body.actorId, ws_id, "schema:edit", db)
        name = body.name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="模板名称不能为空。")
        project = db.execute(
            "SELECT id, title, meeting_date FROM meetings WHERE id = ? AND workspace_id = ?",
            (body.projectId, ws_id),
        ).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="来源项目不属于当前工作空间。")
        if not body.taskIds:
            raise HTTPException(status_code=422, detail="至少选择一项任务才能保存模板。")
        if len(body.taskIds) != len(set(body.taskIds)):
            raise HTTPException(status_code=422, detail="请勿重复选择同一项任务。")
        placeholders = ",".join("?" for _ in body.taskIds)
        rows = db.execute(
            f"""
            SELECT task.*
            FROM project_tasks AS task
            WHERE task.workspace_id = ? AND task.meeting_id = ?
              AND task.id IN ({placeholders})
            ORDER BY task.task_order, task.created_at, task.id
            """,
            (ws_id, body.projectId, *body.taskIds),
        ).fetchall()
        if len(rows) != len(body.taskIds):
            raise HTTPException(status_code=422, detail="所选任务必须全部属于来源项目。")
        project_start = date.fromisoformat(project["meeting_date"])
        selected_tasks = [{
            "id": row["id"],
            "title": row["title"],
            "sourcePassage": row["source_passage"],
            "checklistItems": json.loads(row["checklist_items_json"] or "[]"),
            "groupName": row["group_name"] or "",
            "dependsOnTaskIds": json.loads(row["dependency_ids_json"] or "[]"),
            "assigneeId": row["assignee_id"],
            "assigneeName": row["assignee_name"],
            "dueDate": row["due_date"],
            "taskOrder": row["task_order"],
        } for row in rows]
        template_tasks = snapshot_selected_tasks(selected_tasks, project_start)
        template_id = f"project_checklist_template_{uuid.uuid4().hex[:12]}"
        now = utc_now_iso()
        db.execute(
            """
            INSERT INTO project_checklist_templates
                (id, workspace_id, name, description, source_project_id,
                 tasks_json, created_by, created_at, updated_at)
            VALUES (?, ?, ?, '', ?, ?, ?, ?, ?)
            """,
            (template_id, ws_id, name, body.projectId,
             json.dumps(template_tasks, ensure_ascii=False), body.actorId, now, now),
        )
        db.commit()
        saved = db.execute(
            """
            SELECT template.*, project.title AS source_project_title
            FROM project_checklist_templates AS template
            LEFT JOIN meetings AS project
              ON project.id = template.source_project_id
             AND project.workspace_id = template.workspace_id
            WHERE template.workspace_id = ? AND template.id = ?
            """,
            (ws_id, template_id),
        ).fetchone()
        return project_checklist_template_from_row(saved)

    @app.patch("/api/workspaces/{ws_id}/project-checklist-templates/{template_id}")
    def update_project_checklist_template(
        ws_id: str,
        template_id: str,
        body: UpdateProjectChecklistTemplatePayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        verify_permission(body.actorId, ws_id, "schema:edit", db)
        row = db.execute(
            """
            SELECT template.*, project.title AS source_project_title
            FROM project_checklist_templates AS template
            LEFT JOIN meetings AS project
              ON project.id = template.source_project_id
             AND project.workspace_id = template.workspace_id
            WHERE template.workspace_id = ? AND template.id = ?
            """,
            (ws_id, template_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="找不到当前工作空间中的任务清单模板。")
        name = body.name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="模板名称不能为空。")

        template = project_checklist_template_from_row(row)
        existing_by_id = {task["id"]: task for task in template["tasks"]}
        requested_ids = [task.id for task in body.tasks]
        if len(requested_ids) != len(set(requested_ids)):
            raise HTTPException(status_code=422, detail="请勿重复编辑同一项模板任务。")
        if not set(requested_ids).issubset(existing_by_id):
            raise HTTPException(status_code=422, detail="所编辑任务必须属于当前模板。")
        requested_orders = [task.taskOrder for task in body.tasks]
        if len(requested_orders) != len(set(requested_orders)):
            raise HTTPException(status_code=422, detail="模板任务排序不能重复。")

        edited_tasks = []
        for draft in body.tasks:
            title = draft.title.strip()
            if not title:
                raise HTTPException(status_code=422, detail="任务名称不能为空。")
            assignee = None
            if draft.assigneeId:
                assignee = db.execute(
                    "SELECT id, name FROM members WHERE id = ? AND workspace_id = ?",
                    (draft.assigneeId, ws_id),
                ).fetchone()
                if not assignee:
                    raise HTTPException(status_code=422, detail="负责人必须属于当前工作空间。")
            edited_tasks.append({
                "id": draft.id,
                "title": title,
                "sourcePassage": draft.sourcePassage,
                "checklistItems": normalize_checklist_items(draft.checklistItems),
                "assigneeId": assignee["id"] if assignee else "",
                "assigneeName": assignee["name"] if assignee else "",
                "dueDateOffsetDays": draft.dueDateOffsetDays,
                "taskOrder": draft.taskOrder,
                "groupName": draft.groupName if draft.groupName is not None else existing_by_id[draft.id].get("groupName", ""),
                "dependsOnTaskIds": (
                    draft.dependsOnTaskIds
                    if draft.dependsOnTaskIds is not None
                    else existing_by_id[draft.id].get("dependsOnTaskIds", [])
                ),
            })
        for index, task in enumerate(sorted(edited_tasks, key=lambda item: item["taskOrder"]), start=1):
            task["taskOrder"] = index
        validate_template_task_dependencies(edited_tasks)

        db.execute(
            """
            UPDATE project_checklist_templates
            SET name = ?, tasks_json = ?, updated_at = ?
            WHERE workspace_id = ? AND id = ?
            """,
            (
                name,
                json.dumps(edited_tasks, ensure_ascii=False),
                utc_now_iso(),
                ws_id,
                template_id,
            ),
        )
        db.commit()
        updated = db.execute(
            """
            SELECT template.*, project.title AS source_project_title
            FROM project_checklist_templates AS template
            LEFT JOIN meetings AS project
              ON project.id = template.source_project_id
             AND project.workspace_id = template.workspace_id
            WHERE template.workspace_id = ? AND template.id = ?
            """,
            (ws_id, template_id),
        ).fetchone()
        return project_checklist_template_from_row(updated)

    @app.post(
        "/api/workspaces/{ws_id}/project-checklist-templates/{template_id}/copy",
        status_code=201,
    )
    def copy_project_checklist_template(
        ws_id: str,
        template_id: str,
        body: CopyProjectChecklistTemplatePayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        verify_permission(body.actorId, ws_id, "schema:edit", db)
        row = db.execute(
            """
            SELECT template.*, project.title AS source_project_title
            FROM project_checklist_templates AS template
            LEFT JOIN meetings AS project
              ON project.id = template.source_project_id
             AND project.workspace_id = template.workspace_id
            WHERE template.workspace_id = ? AND template.id = ?
            """,
            (ws_id, template_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="找不到当前工作空间中的任务清单模板。")
        name = (body.name or f"{row['name']}（副本）").strip()
        if not name:
            raise HTTPException(status_code=422, detail="模板名称不能为空。")
        now = utc_now_iso()
        copied_id = f"project_checklist_template_{uuid.uuid4().hex[:12]}"
        db.execute(
            """
            INSERT INTO project_checklist_templates
                (id, workspace_id, name, description, source_project_id,
                 tasks_json, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                copied_id,
                ws_id,
                name,
                row["description"],
                row["source_project_id"],
                row["tasks_json"],
                body.actorId,
                now,
                now,
            ),
        )
        db.commit()
        copied = db.execute(
            """
            SELECT template.*, project.title AS source_project_title
            FROM project_checklist_templates AS template
            LEFT JOIN meetings AS project
              ON project.id = template.source_project_id
             AND project.workspace_id = template.workspace_id
            WHERE template.workspace_id = ? AND template.id = ?
            """,
            (ws_id, copied_id),
        ).fetchone()
        return project_checklist_template_from_row(copied)

    @app.delete(
        "/api/workspaces/{ws_id}/project-checklist-templates/{template_id}",
        status_code=204,
    )
    def delete_project_checklist_template(
        ws_id: str,
        template_id: str,
        body: CopyProjectChecklistTemplatePayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        verify_permission(body.actorId, ws_id, "schema:edit", db)
        cursor = db.execute(
            "DELETE FROM project_checklist_templates WHERE workspace_id = ? AND id = ?",
            (ws_id, template_id),
        )
        if not cursor.rowcount:
            raise HTTPException(status_code=404, detail="找不到当前工作空间中的任务清单模板。")
        db.commit()
        return Response(status_code=204)

    @app.post("/api/workspaces/{ws_id}/project-checklist-templates/{template_id}/preview")
    def preview_project_checklist_template(
        ws_id: str,
        template_id: str,
        body: ProjectChecklistTemplateApplyPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        verify_permission(body.actorId, ws_id, "schema:edit", db)
        row = db.execute(
            """
            SELECT template.*, project.title AS source_project_title
            FROM project_checklist_templates AS template
            LEFT JOIN meetings AS project
              ON project.id = template.source_project_id
             AND project.workspace_id = template.workspace_id
            WHERE template.workspace_id = ? AND template.id = ?
            """,
            (ws_id, template_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="找不到当前工作空间中的任务清单模板。")
        template = project_checklist_template_from_row(row)
        tasks = checklist_template_tasks_for_selection(
            template, body.tasks, body.projectStartDate, ws_id, db,
        )
        return {
            "template": {
                "id": template["id"],
                "name": template["name"],
                "sourceProjectId": template["sourceProjectId"],
                "sourceProjectTitle": template["sourceProjectTitle"],
            },
            "tasks": tasks,
        }

    @app.post("/api/workspaces/{ws_id}/project-checklist-templates/{template_id}/apply", status_code=201)
    def apply_project_checklist_template(
        ws_id: str,
        template_id: str,
        body: ApplyProjectChecklistTemplatePayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        verify_permission(body.actorId, ws_id, "schema:edit", db)
        project = db.execute(
            "SELECT id, title FROM meetings WHERE id = ? AND workspace_id = ?",
            (body.projectId, ws_id),
        ).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="目标项目不属于当前工作空间。")
        row = db.execute(
            """
            SELECT template.*, source.title AS source_project_title
            FROM project_checklist_templates AS template
            LEFT JOIN meetings AS source
              ON source.id = template.source_project_id
             AND source.workspace_id = template.workspace_id
            WHERE template.workspace_id = ? AND template.id = ?
            """,
            (ws_id, template_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="找不到当前工作空间中的任务清单模板。")
        template = project_checklist_template_from_row(row)
        tasks = checklist_template_tasks_for_selection(
            template, body.tasks, body.projectStartDate, ws_id, db,
        )
        now = utc_now_iso()
        created_ids = []
        db.execute("BEGIN IMMEDIATE")
        try:
            current_order = db.execute(
                """
                SELECT COALESCE(MAX(task_order), 0)
                FROM project_tasks
                WHERE workspace_id = ? AND meeting_id = ?
                """,
                (ws_id, body.projectId),
            ).fetchone()[0]
            created_id_by_template_id = {
                task["id"]: f"task_{uuid.uuid4().hex[:12]}"
                for task in tasks
            }
            for task_index, task in enumerate(tasks, start=1):
                task_id = created_id_by_template_id[task["id"]]
                dependency_ids = [
                    created_id_by_template_id[dependency_id]
                    for dependency_id in task["dependsOnTaskIds"]
                    if dependency_id in created_id_by_template_id
                ]
                db.execute(
                    """
                    INSERT INTO project_tasks
                        (id, workspace_id, meeting_id, title, assignee_id, assignee_name,
                         due_date, start_date, end_date, source_passage, checklist_items_json,
                         dependency_ids_json, group_name, task_order, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?, ?, ?, 'open', ?, ?)
                    """,
                    (
                        task_id, ws_id, body.projectId, task["title"], task["assigneeId"],
                        task["assigneeName"], task["dueDate"] or None, task["sourcePassage"],
                        json.dumps(task["checklistItems"], ensure_ascii=False),
                        json.dumps(dependency_ids, ensure_ascii=False), task["groupName"],
                        current_order + task_index, now, now,
                    ),
                )
                created_ids.append(task_id)
            db.commit()
        except Exception:
            db.rollback()
            raise
        by_id = {
            task["id"]: task
            for task in project_tasks_for_workspace(ws_id, db)
            if task["id"] in created_ids
        }
        return {"created": [by_id[task_id] for task_id in created_ids]}

    @app.get("/api/workspaces/{ws_id}/tasks")
    def list_project_tasks(
        ws_id: str,
        actor_id: str | None = Query(default=None, alias="actorId"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        if actor_id:
            get_member_in_workspace(actor_id, ws_id, db)
        return project_tasks_for_workspace(ws_id, db, actor_id)

    def ensure_project_task(ws_id: str, task_id: str, db: sqlite3.Connection) -> None:
        task = db.execute(
            "SELECT id FROM project_tasks WHERE workspace_id = ? AND id = ?",
            (ws_id, task_id),
        ).fetchone()
        if not task:
            raise HTTPException(status_code=404, detail="在当前工作空间中找不到这条项目任务。")

    @app.get("/api/workspaces/{ws_id}/tasks/{task_id}/comments")
    def list_task_comments(
        ws_id: str,
        task_id: str,
        actor_id: str | None = Query(default=None, alias="actorId"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        ensure_project_task(ws_id, task_id, db)
        if actor_id:
            get_member_in_workspace(actor_id, ws_id, db)
        rows = db.execute(
            """
            SELECT * FROM task_comments
            WHERE workspace_id = ? AND task_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (ws_id, task_id),
        ).fetchall()
        if actor_id:
            read_at = rows[-1]["created_at"] if rows else utc_now_iso()
            db.execute(
                """
                INSERT INTO task_comment_reads (workspace_id, task_id, member_id, last_read_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(workspace_id, task_id, member_id)
                DO UPDATE SET last_read_at = excluded.last_read_at
                """,
                (ws_id, task_id, actor_id, read_at),
            )
            db.commit()
        return {"comments": [comment_from_row(row) for row in rows], "unreadCount": 0}

    @app.post("/api/workspaces/{ws_id}/tasks/{task_id}/comments", status_code=201)
    def create_task_comment(
        ws_id: str,
        task_id: str,
        body: TaskCommentPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        ensure_project_task(ws_id, task_id, db)
        author = get_member_in_workspace(body.actorId, ws_id, db)
        content = body.content.strip()
        if not content:
            raise HTTPException(status_code=422, detail="评论内容不能为空。")
        now = utc_now_iso()
        comment_id = f"comment_{uuid.uuid4().hex[:12]}"
        db.execute(
            """
            INSERT INTO task_comments
                (id, workspace_id, task_id, author_id, author_name, content, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (comment_id, ws_id, task_id, author["id"], author["name"], content, now, now),
        )
        db.execute(
            """
            INSERT INTO task_comment_reads (workspace_id, task_id, member_id, last_read_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(workspace_id, task_id, member_id)
            DO UPDATE SET last_read_at = excluded.last_read_at
            """,
            (ws_id, task_id, author["id"], now),
        )
        db.commit()
        row = db.execute("SELECT * FROM task_comments WHERE id = ?", (comment_id,)).fetchone()
        return comment_from_row(row)

    @app.put("/api/workspaces/{ws_id}/tasks/{task_id}/comments/{comment_id}")
    def update_task_comment(
        ws_id: str,
        task_id: str,
        comment_id: str,
        body: TaskCommentPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        ensure_project_task(ws_id, task_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        row = db.execute(
            """
            SELECT * FROM task_comments
            WHERE workspace_id = ? AND task_id = ? AND id = ?
            """,
            (ws_id, task_id, comment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="找不到这条评论。")
        if row["author_id"] != body.actorId:
            raise HTTPException(status_code=403, detail="只有评论作者可以编辑这条评论。")
        content = body.content.strip()
        if not content:
            raise HTTPException(status_code=422, detail="评论内容不能为空。")
        updated_at = utc_now_iso()
        db.execute(
            "UPDATE task_comments SET content = ?, updated_at = ? WHERE id = ?",
            (content, updated_at, comment_id),
        )
        db.commit()
        updated = db.execute("SELECT * FROM task_comments WHERE id = ?", (comment_id,)).fetchone()
        return comment_from_row(updated)

    @app.delete("/api/workspaces/{ws_id}/tasks/{task_id}/comments/{comment_id}")
    def delete_task_comment(
        ws_id: str,
        task_id: str,
        comment_id: str,
        body: TaskActorPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, bool]:
        ensure_workspace(ws_id, db)
        ensure_project_task(ws_id, task_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        row = db.execute(
            """
            SELECT author_id FROM task_comments
            WHERE workspace_id = ? AND task_id = ? AND id = ?
            """,
            (ws_id, task_id, comment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="找不到这条评论。")
        if row["author_id"] != body.actorId:
            raise HTTPException(status_code=403, detail="只有评论作者可以删除这条评论。")
        db.execute("DELETE FROM task_comments WHERE id = ?", (comment_id,))
        db.commit()
        return {"deleted": True}

    @app.get("/api/workspaces/{ws_id}/tasks/{task_id}/attachments")
    def list_task_attachments(
        ws_id: str,
        task_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        ensure_project_task(ws_id, task_id, db)
        rows = db.execute(
            """
            SELECT id, workspace_id, task_id, uploader_id, uploader_name,
                   file_name, media_type, size_bytes, created_at
            FROM task_attachments
            WHERE workspace_id = ? AND task_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (ws_id, task_id),
        ).fetchall()
        base_url = f"/api/workspaces/{ws_id}/tasks/{task_id}/attachments"
        return [attachment_from_row(row, f"{base_url}/{row['id']}") for row in rows]

    @app.post("/api/workspaces/{ws_id}/tasks/{task_id}/attachments", status_code=201)
    async def upload_task_attachment(
        ws_id: str,
        task_id: str,
        request: Request,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        ensure_project_task(ws_id, task_id, db)
        try:
            form = await request.form()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="无法读取附件表单。") from exc
        upload = form.get("file")
        uploader_id = str(form.get("uploaderId", "")).strip()
        if not upload or not hasattr(upload, "read") or not uploader_id:
            raise HTTPException(status_code=422, detail="请选择附件并提供上传者。")
        uploader = get_member_in_workspace(uploader_id, ws_id, db)
        file_name = safe_attachment_name(getattr(upload, "filename", None))
        suffix = Path(file_name).suffix.lower()
        if not file_name or suffix not in ATTACHMENT_EXTENSIONS:
            raise HTTPException(status_code=415, detail="仅支持常见文档和图片格式。")
        content = await upload.read(MAX_ATTACHMENT_SIZE + 1)
        if not content:
            raise HTTPException(status_code=422, detail="附件内容不能为空。")
        if len(content) > MAX_ATTACHMENT_SIZE:
            raise HTTPException(status_code=413, detail="附件不能超过 25 MB。")
        content_type = mimetypes.guess_type(file_name)[0] or "application/octet-stream"
        now = utc_now_iso()
        attachment_id = f"attachment_{uuid.uuid4().hex[:12]}"
        db.execute(
            """
            INSERT INTO task_attachments
                (id, workspace_id, task_id, uploader_id, uploader_name,
                 file_name, media_type, size_bytes, content, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                attachment_id, ws_id, task_id, uploader["id"], uploader["name"],
                file_name, content_type, len(content), content, now,
            ),
        )
        db.commit()
        row = db.execute(
            """
            SELECT id, workspace_id, task_id, uploader_id, uploader_name,
                   file_name, media_type, size_bytes, created_at
            FROM task_attachments WHERE id = ?
            """,
            (attachment_id,),
        ).fetchone()
        download_url = f"/api/workspaces/{ws_id}/tasks/{task_id}/attachments/{attachment_id}"
        return attachment_from_row(row, download_url)

    @app.get("/api/workspaces/{ws_id}/tasks/{task_id}/attachments/{attachment_id}")
    def download_task_attachment(
        ws_id: str,
        task_id: str,
        attachment_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        ensure_workspace(ws_id, db)
        ensure_project_task(ws_id, task_id, db)
        row = db.execute(
            """
            SELECT file_name, media_type, content FROM task_attachments
            WHERE workspace_id = ? AND task_id = ? AND id = ?
            """,
            (ws_id, task_id, attachment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="找不到这份附件。")
        encoded_name = quote(row["file_name"], safe="")
        return Response(
            content=row["content"],
            media_type=row["media_type"],
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.delete("/api/workspaces/{ws_id}/tasks/{task_id}/attachments/{attachment_id}")
    def delete_task_attachment(
        ws_id: str,
        task_id: str,
        attachment_id: str,
        uploader_id: str = Query(alias="uploaderId"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, bool]:
        ensure_workspace(ws_id, db)
        ensure_project_task(ws_id, task_id, db)
        get_member_in_workspace(uploader_id, ws_id, db)
        row = db.execute(
            """
            SELECT uploader_id FROM task_attachments
            WHERE workspace_id = ? AND task_id = ? AND id = ?
            """,
            (ws_id, task_id, attachment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="找不到这份附件。")
        if row["uploader_id"] != uploader_id:
            raise HTTPException(status_code=403, detail="只有附件上传者可以删除这份附件。")
        db.execute("DELETE FROM task_attachments WHERE id = ?", (attachment_id,))
        db.commit()
        return {"deleted": True}

    @app.patch("/api/workspaces/{ws_id}/tasks/{task_id}")
    def update_project_task_schedule(
        ws_id: str,
        task_id: str,
        body: UpdateProjectTaskSchedulePayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(body.actorId, ws_id, db)
        task = db.execute(
            "SELECT * FROM project_tasks WHERE workspace_id = ? AND id = ?",
            (ws_id, task_id),
        ).fetchone()
        if not task:
            raise HTTPException(status_code=404, detail="在当前工作空间中找不到这条项目任务。")
        provided = body.model_fields_set - {"actorId"}
        if not (
            task["assignee_id"] == body.actorId
            and provided
            and provided <= {"status", "dueDate"}
        ):
            verify_permission(body.actorId, ws_id, "schema:edit", db)
        start_date = body.startDate.isoformat() if "startDate" in provided and body.startDate else task["start_date"]
        end_date = body.endDate.isoformat() if "endDate" in provided and body.endDate else task["end_date"]
        due_date = task["due_date"]
        if "dueDate" in provided:
            if body.dueDate is None:
                raise HTTPException(status_code=422, detail="截止日期不能为空。")
            due_date = body.dueDate.isoformat()
        if "startDate" in provided and body.startDate is None:
            start_date = None
        if "endDate" in provided and body.endDate is None:
            end_date = None
        if (start_date is None) != (end_date is None):
            raise HTTPException(status_code=422, detail="开始日期和结束日期必须同时填写或同时清空。")
        if start_date and end_date and start_date > end_date:
            raise HTTPException(status_code=422, detail="开始日期不能晚于结束日期。")
        title = task["title"]
        assignee_id = task["assignee_id"]
        assignee_name = task["assignee_name"]
        status = task["status"]
        source_passage = task["source_passage"]
        group_name = task["group_name"] or ""
        checklist_items = normalize_checklist_items(json.loads(task["checklist_items_json"] or "[]"))
        dependency_ids = json.loads(task["dependency_ids_json"] or "[]")
        if "title" in provided:
            title = body.title.strip() if body.title else ""
            if not title:
                raise HTTPException(status_code=422, detail="任务名称不能为空。")
        if "assigneeId" in provided:
            if not body.assigneeId:
                raise HTTPException(status_code=422, detail="请选择当前工作空间内的负责人。")
            assignee = get_member_in_workspace(body.assigneeId, ws_id, db)
            assignee_id = assignee["id"]
            assignee_name = assignee["name"]
        if "status" in provided:
            if body.status is None:
                raise HTTPException(status_code=422, detail="任务状态不能为空。")
            status = body.status
        if "sourcePassage" in provided:
            source_passage = body.sourcePassage or ""
        if "groupName" in provided:
            group_name = body.groupName or ""
        if "checklistItems" in provided:
            checklist_items = normalize_checklist_items(body.checklistItems)
        if "dependsOnTaskIds" in provided:
            if body.dependsOnTaskIds is None:
                raise HTTPException(status_code=422, detail="前置任务列表不能为空。")
            if len(body.dependsOnTaskIds) != len(set(body.dependsOnTaskIds)):
                raise HTTPException(status_code=422, detail="请勿重复选择同一项前置任务。")
            if task_id in body.dependsOnTaskIds:
                raise HTTPException(status_code=422, detail="任务不能以前置自身。")
            placeholders = ",".join("?" for _ in body.dependsOnTaskIds)
            dependency_rows = []
            if body.dependsOnTaskIds:
                dependency_rows = db.execute(
                    f"""
                    SELECT id, meeting_id FROM project_tasks
                    WHERE workspace_id = ? AND id IN ({placeholders})
                    """,
                    (ws_id, *body.dependsOnTaskIds),
                ).fetchall()
            if len(dependency_rows) != len(body.dependsOnTaskIds) or any(
                row["meeting_id"] != task["meeting_id"] for row in dependency_rows
            ):
                raise HTTPException(status_code=422, detail="前置任务必须属于同一项目。")
            graph_rows = db.execute(
                "SELECT id, dependency_ids_json FROM project_tasks WHERE workspace_id = ? AND meeting_id = ?",
                (ws_id, task["meeting_id"]),
            ).fetchall()
            graph = {
                row["id"]: json.loads(row["dependency_ids_json"] or "[]")
                for row in graph_rows
            }
            graph[task_id] = body.dependsOnTaskIds

            def reaches_task(candidate_id: str, seen: set[str]) -> bool:
                if candidate_id == task_id:
                    return True
                if candidate_id in seen:
                    return False
                seen.add(candidate_id)
                return any(reaches_task(item, seen) for item in graph.get(candidate_id, []))

            if any(reaches_task(dependency_id, set()) for dependency_id in body.dependsOnTaskIds):
                raise HTTPException(status_code=422, detail="任务前置关系不能形成循环。")
            dependency_ids = body.dependsOnTaskIds
        db.execute(
            """
            UPDATE project_tasks
            SET title = ?, assignee_id = ?, assignee_name = ?, due_date = ?, status = ?, source_passage = ?,
                checklist_items_json = ?, dependency_ids_json = ?, group_name = ?, start_date = ?, end_date = ?, updated_at = ?
            WHERE workspace_id = ? AND id = ?
            """,
            (
                title, assignee_id, assignee_name, due_date, status, source_passage,
                json.dumps(checklist_items, ensure_ascii=False),
                json.dumps(dependency_ids, ensure_ascii=False), group_name, start_date, end_date,
                utc_now_iso(),
                ws_id,
                task_id,
            ),
        )
        db.commit()
        updated = next(
            task for task in project_tasks_for_workspace(ws_id, db) if task["id"] == task_id
        )
        return updated

    @app.get("/api/workspaces/{ws_id}/meeting-actions")
    def list_member_meeting_actions(
        ws_id: str,
        assigneeId: str | None = Query(default=None),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        if assigneeId:
            get_member_in_workspace(assigneeId, ws_id, db)
            rows = db.execute(
                """
                SELECT * FROM meeting_actions
                WHERE workspace_id = ? AND assignee_id = ?
                ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, due_date, created_at
                """,
                (ws_id, assigneeId),
            ).fetchall()
        else:
            rows = db.execute(
                """
                SELECT * FROM meeting_actions WHERE workspace_id = ?
                ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, due_date, created_at
                """,
                (ws_id,),
            ).fetchall()
        return [meeting_action_from_row(row) for row in rows]

    @app.patch("/api/workspaces/{ws_id}/meeting-actions/{action_id}")
    def update_meeting_action(
        ws_id: str,
        action_id: str,
        body: UpdateMeetingActionPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        action = db.execute(
            "SELECT * FROM meeting_actions WHERE workspace_id = ? AND id = ?",
            (ws_id, action_id),
        ).fetchone()
        if not action:
            raise HTTPException(status_code=404, detail="在当前工作空间中找不到这条会议行动项。")
        actor = get_member_in_workspace(body.actorId, ws_id, db)
        if actor["id"] != action["assignee_id"]:
            raise HTTPException(status_code=403, detail="只有负责人可以更新这条行动项。")

        now = utc_now_iso()
        completed_at = action["completed_at"]
        if body.status == "completed" and completed_at is None:
            completed_at = now
        elif body.status == "open":
            completed_at = None
        db.execute(
            """
            UPDATE meeting_actions
            SET status = ?, updated_at = ?, completed_at = ?
            WHERE workspace_id = ? AND id = ?
            """,
            (body.status, now, completed_at, ws_id, action_id),
        )
        db.commit()
        row = db.execute(
            "SELECT * FROM meeting_actions WHERE workspace_id = ? AND id = ?",
            (ws_id, action_id),
        ).fetchone()
        return meeting_action_from_row(row)

    @app.get("/api/workspaces/{ws_id}/meetings/{meeting_id}/export.md")
    def export_meeting_markdown(
        ws_id: str,
        meeting_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        ensure_workspace(ws_id, db)
        meeting = meeting_with_actions(ws_id, meeting_id, db)
        open_actions = [action for action in meeting["actions"] if action["status"] == "open"]
        completed_actions = [action for action in meeting["actions"] if action["status"] == "completed"]
        lines = [
            f"# {meeting['title']}",
            "",
            f"Date: {meeting['meetingDate']}",
            "",
            "## Meeting notes",
            "",
            meeting["notes"],
            "",
            "## Outstanding actions",
            "",
        ]
        if open_actions:
            for action in open_actions:
                due_date = f" (due {action['dueDate']})" if action["dueDate"] else ""
                lines.extend(
                    [
                        f"- [ ] {action['title']} — {action['assigneeName']}{due_date}",
                        f"  - From notes: {action['sourcePassage']}",
                    ]
                )
        else:
            lines.append("None")
        lines.extend(["", "## Completed actions", ""])
        if completed_actions:
            for action in completed_actions:
                due_date = f" (due {action['dueDate']})" if action["dueDate"] else ""
                lines.extend(
                    [
                        f"- [x] {action['title']} — {action['assigneeName']}{due_date}",
                        f"  - Completed: {action['completedAt']}",
                        f"  - From notes: {action['sourcePassage']}",
                    ]
                )
        else:
            lines.append("None")
        return Response(
            "\n".join(lines) + "\n",
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="meeting-{meeting_id}.md"'},
        )

    @app.get("/api/workspaces/{ws_id}/meetings/{meeting_id}/export.ics")
    def export_meeting_ics(
        ws_id: str,
        meeting_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        ensure_workspace(ws_id, db)
        meeting = meeting_with_actions(ws_id, meeting_id, db)
        if not meeting["startUtc"] or not meeting["endUtc"]:
            raise HTTPException(
                status_code=409,
                detail="这份会议尚未确认起止时间，请先确认会议时段后再导出邀请。",
            )
        content = render_meeting_ics(meeting)
        return Response(
            content,
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="meeting-{meeting_id}.ics"'},
        )

    @app.get("/api/workspaces/{ws_id}/meetings/{meeting_id}/export/action-items.ics")
    def export_meeting_action_items_ics(
        ws_id: str,
        meeting_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        ensure_workspace(ws_id, db)
        meeting = meeting_with_actions(ws_id, meeting_id, db)
        dated_actions = [
            action for action in meeting["actions"] if str(action.get("dueDate") or "").strip()
        ]
        if not dated_actions:
            raise HTTPException(status_code=409, detail="没有带截止日期的行动项可导出为日历。")
        content = render_action_items_ics(dated_actions)
        return Response(
            content,
            media_type="text/calendar; charset=utf-8",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="meeting-{meeting_id}-action-items.ics"'
                )
            },
        )

    @app.get("/api/workspaces/{ws_id}/meetings/{meeting_id}/export/agenda.md")
    def export_meeting_agenda_markdown(
        ws_id: str,
        meeting_id: str,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        ensure_workspace(ws_id, db)
        meeting = meeting_with_actions(ws_id, meeting_id, db)
        lines = [
            f"# {meeting['title']}",
            "",
            f"Date: {meeting['meetingDate']}",
            "",
            "## Agenda",
            "",
        ]
        if meeting["agendaItems"]:
            for item in meeting["agendaItems"]:
                line = f"- {item['title']}"
                if item["ownerName"]:
                    line += f" — {item['ownerName']}"
                if item["estimatedMinutes"] is not None:
                    line += f" ({item['estimatedMinutes']} min)"
                lines.append(line)
        else:
            lines.append("暂无议题")
        return Response(
            "\n".join(lines) + "\n",
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="meeting-{meeting_id}-agenda.md"'},
        )

    @app.post("/api/workspaces/{ws_id}/docs", status_code=201)
    def create_doc_card(
        ws_id: str,
        body: CreateDocCardPayload,
        x_actor_id: str | None = Header(default=None),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        verify_permission(x_actor_id, ws_id, "doc:edit", db)
        now = utc_now_iso()
        doc = {
            "id": f"doc_{uuid.uuid4().hex[:8]}",
            "workspaceId": ws_id,
            **body.model_dump(),
            "updatedAt": now,
        }
        db.execute(
            "INSERT INTO knowledge_docs VALUES (?, ?, ?, ?)",
            (doc["id"], ws_id, json.dumps(doc, ensure_ascii=False), now),
        )
        db.commit()
        return doc

    @app.get("/api/workspaces/{ws_id}/leave-requests")
    def list_leave_requests(
        ws_id: str,
        employee_id: str | None = Query(default=None, alias="employeeId"),
        manager_id: str | None = Query(default=None, alias="managerId"),
        status: Literal["pending", "approved", "declined", "cancelled"] | None = Query(default=None),
        department_id: str | None = Query(default=None, alias="departmentId"),
        team_id: str | None = Query(default=None, alias="teamId"),
        start_date: date | None = Query(default=None, alias="startDate"),
        end_date: date | None = Query(default=None, alias="endDate"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        if start_date and end_date and start_date > end_date:
            raise HTTPException(status_code=422, detail="startDate must be on or before endDate")
        if department_id and team_id and department_id != team_id:
            raise HTTPException(status_code=422, detail="departmentId and teamId must match")
        filter_department_id = department_id or team_id
        if filter_department_id:
            department = db.execute(
                "SELECT id FROM departments WHERE id = ? AND workspace_id = ?",
                (filter_department_id, ws_id),
            ).fetchone()
            if not department:
                raise HTTPException(
                    status_code=404,
                    detail=f"Department '{filter_department_id}' not found in workspace '{ws_id}'",
                )
        if employee_id:
            get_member_in_workspace(employee_id, ws_id, db)
            rows = db.execute(
                "SELECT payload_json FROM leave_requests WHERE workspace_id = ? AND employee_id = ? ORDER BY created_at DESC",
                (ws_id, employee_id),
            ).fetchall()
            requests = [json.loads(row["payload_json"]) for row in rows]
            if status:
                requests = [request for request in requests if request["status"] == status]
            if filter_department_id:
                requests = [request for request in requests if request["departmentId"] == filter_department_id]
            if start_date:
                requests = [request for request in requests if request["endDate"] >= start_date.isoformat()]
            if end_date:
                requests = [request for request in requests if request["startDate"] <= end_date.isoformat()]
            return requests
        elif manager_id:
            report_ids, member_names, member_managers = manager_leave_scope(manager_id, ws_id, db)
            rows = db.execute(
                "SELECT payload_json FROM leave_requests WHERE workspace_id = ? ORDER BY created_at DESC",
                (ws_id,),
            ).fetchall()
            all_requests = [json.loads(row["payload_json"]) for row in rows]
            approved = [request for request in all_requests if request["status"] == "approved"]
            result = []
            for request in all_requests:
                if request["employeeId"] not in report_ids:
                    continue
                if status and request["status"] != status:
                    continue
                if filter_department_id and request["departmentId"] != filter_department_id:
                    continue
                if employee_id and request["employeeId"] != employee_id:
                    continue
                if start_date and request["endDate"] < start_date.isoformat():
                    continue
                if end_date and request["startDate"] > end_date.isoformat():
                    continue
                assigned_manager_id = request.get("assignedManagerId") or member_managers.get(request["employeeId"])
                request["assignedManagerId"] = assigned_manager_id
                request["assignedManagerName"] = member_names.get(assigned_manager_id, "")
                if request["status"] == "pending":
                    request["overlappingApproved"] = [
                        {
                            **other,
                            "overlapStartDate": max(request["startDate"], other["startDate"]),
                            "overlapEndDate": min(request["endDate"], other["endDate"]),
                        }
                        for other in approved
                        if other["departmentId"] == request["departmentId"]
                        and requests_overlap(request, other)
                    ]
                result.append(request)
            return result
        else:
            rows = db.execute(
                "SELECT payload_json FROM leave_requests WHERE workspace_id = ? AND json_extract(payload_json, '$.status') = 'approved' ORDER BY created_at DESC",
                (ws_id,),
            ).fetchall()
        return [_team_leave_calendar_record(json.loads(row["payload_json"])) for row in rows]

    @app.get("/api/workspaces/{ws_id}/leave-requests/pending")
    def list_pending_leave_requests(
        ws_id: str,
        manager_id: str = Query(alias="managerId"),
        employee_id: str | None = Query(default=None, alias="employeeId"),
        department_id: str | None = Query(default=None, alias="departmentId"),
        team_id: str | None = Query(default=None, alias="teamId"),
        start_date: date | None = Query(default=None, alias="startDate"),
        end_date: date | None = Query(default=None, alias="endDate"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        if start_date and end_date and start_date > end_date:
            raise HTTPException(status_code=422, detail="startDate must be on or before endDate")
        if department_id and team_id and department_id != team_id:
            raise HTTPException(status_code=422, detail="departmentId and teamId must match")
        filter_department_id = department_id or team_id
        if filter_department_id:
            department = db.execute(
                "SELECT id FROM departments WHERE id = ? AND workspace_id = ?",
                (filter_department_id, ws_id),
            ).fetchone()
            if not department:
                raise HTTPException(
                    status_code=404,
                    detail=f"Department '{filter_department_id}' not found in workspace '{ws_id}'",
                )
        report_ids, member_names, member_managers = manager_leave_scope(manager_id, ws_id, db)
        if employee_id:
            get_member_in_workspace(employee_id, ws_id, db)
        rows = db.execute(
            "SELECT payload_json FROM leave_requests WHERE workspace_id = ? ORDER BY created_at DESC",
            (ws_id,),
        ).fetchall()
        all_requests = [json.loads(row["payload_json"]) for row in rows]
        approved = [request for request in all_requests if request["status"] == "approved"]
        result = []
        for request in all_requests:
            if request["status"] != "pending" or request["employeeId"] not in report_ids:
                continue
            if employee_id and request["employeeId"] != employee_id:
                continue
            if filter_department_id and request["departmentId"] != filter_department_id:
                continue
            if start_date and request["endDate"] < start_date.isoformat():
                continue
            if end_date and request["startDate"] > end_date.isoformat():
                continue
            assigned_manager_id = request.get("assignedManagerId") or member_managers.get(request["employeeId"])
            request["assignedManagerId"] = assigned_manager_id
            request["assignedManagerName"] = member_names.get(assigned_manager_id, "")
            request["overlappingApproved"] = [
                {
                    **other,
                    "overlapStartDate": max(request["startDate"], other["startDate"]),
                    "overlapEndDate": min(request["endDate"], other["endDate"]),
                }
                for other in approved
                if other["departmentId"] == request["departmentId"]
                and requests_overlap(request, other)
            ]
            result.append(request)
        return result

    def approved_leave_requests_for_range(
        ws_id: str,
        start_date: date,
        end_date: date,
        db: sqlite3.Connection,
    ) -> list[dict[str, Any]]:
        if start_date > end_date:
            raise HTTPException(status_code=422, detail="startDate must be on or before endDate")
        rows = db.execute(
            """
            SELECT payload_json FROM leave_requests
            WHERE workspace_id = ? AND start_date <= ? AND end_date >= ?
                AND json_extract(payload_json, '$.status') = 'approved'
            ORDER BY start_date, employee_id
            """,
            (ws_id, end_date.isoformat(), start_date.isoformat()),
        ).fetchall()
        requests = [json.loads(row["payload_json"]) for row in rows]
        for request in requests:
            request["overlapStartDate"] = max(request["startDate"], start_date.isoformat())
            request["overlapEndDate"] = min(request["endDate"], end_date.isoformat())
        return requests

    @app.get("/api/workspaces/{ws_id}/leave-availability")
    def list_leave_availability(
        ws_id: str,
        start_date: date = Query(alias="startDate"),
        end_date: date = Query(alias="endDate"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        ensure_workspace(ws_id, db)
        return [
            _team_leave_calendar_record(request)
            for request in approved_leave_requests_for_range(ws_id, start_date, end_date, db)
        ]

    @app.get("/api/workspaces/{ws_id}/leave-availability.ics")
    def export_leave_availability_ics(
        ws_id: str,
        start_date: date = Query(alias="startDate"),
        end_date: date = Query(alias="endDate"),
        department_id: str | None = Query(default=None, alias="departmentId"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        ensure_workspace(ws_id, db)
        requests = approved_leave_requests_for_range(ws_id, start_date, end_date, db)
        if department_id:
            requests = [request for request in requests if request["departmentId"] == department_id]
        return Response(
            render_ics(requests),
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="team-leave.ics"'},
        )

    @app.get("/api/workspaces/{ws_id}/leave-availability.csv")
    def export_leave_availability(
        ws_id: str,
        start_date: date = Query(alias="startDate"),
        end_date: date = Query(alias="endDate"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        ensure_workspace(ws_id, db)
        requests = approved_leave_requests_for_range(ws_id, start_date, end_date, db)
        department_rows = db.execute(
            "SELECT id, name FROM departments WHERE workspace_id = ?",
            (ws_id,),
        ).fetchall()
        department_names = {row["id"]: row["name"] for row in department_rows}
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            [
                "employee",
                "department",
                "startDate",
                "endDate",
                "inclusiveDays",
                "overlapStartDate",
                "overlapEndDate",
                "status",
            ]
        )
        writer.writerows(
            [
                request["employeeName"],
                department_names.get(request["departmentId"], ""),
                request["startDate"],
                request["endDate"],
                request["inclusiveDays"],
                request["overlapStartDate"],
                request["overlapEndDate"],
                request["status"],
            ]
            for request in requests
        )
        return Response(
            output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="team-availability.csv"'},
        )

    @app.post("/api/workspaces/{ws_id}/leave-requests", status_code=201)
    def create_leave_request(
        ws_id: str,
        body: CreateLeaveRequestPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        if body.startDate > body.endDate:
            raise HTTPException(422, detail="startDate must be on or before endDate")
        if body.dayPart != "full" and body.startDate != body.endDate:
            raise HTTPException(422, detail="Half-day leave must start and end on the same date")
        employee = get_member_in_workspace(body.employeeId, ws_id, db)
        verify_permission(body.employeeId, ws_id, "ticket:submit", db)
        now = utc_now_iso()
        request = {
            "id": f"leave_{uuid.uuid4().hex[:10]}",
            "workspaceId": ws_id,
            "employeeId": employee["id"],
            "employeeName": employee["name"],
            "departmentId": employee["departmentId"],
            "dayPart": body.dayPart,
            "startDate": body.startDate.isoformat(),
            "endDate": body.endDate.isoformat(),
            "inclusiveDays": (body.endDate - body.startDate).days + 1,
            "durationDays": 0.5 if body.dayPart != "full" else (body.endDate - body.startDate).days + 1,
            "assignedManagerId": employee["managerId"],
            "assignedManagerName": "",
            "note": body.note.strip(),
            "status": "pending",
            "decisionNote": "",
            "createdAt": now,
            "updatedAt": now,
        }
        if employee["managerId"]:
            manager_row = db.execute(
                "SELECT name FROM members WHERE id = ? AND workspace_id = ?",
                (employee["managerId"], ws_id),
            ).fetchone()
            request["assignedManagerName"] = manager_row["name"] if manager_row else ""
        db.execute(
            "INSERT INTO leave_requests (id, workspace_id, employee_id, start_date, end_date, payload_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                request["id"], ws_id, employee["id"], request["startDate"],
                request["endDate"], json.dumps(request, ensure_ascii=False), now, now,
            ),
        )
        db.commit()
        return request

    @app.delete("/api/workspaces/{ws_id}/leave-requests/{request_id}")
    def cancel_leave_request(
        ws_id: str,
        request_id: str,
        employee_id: str = Query(alias="employeeId"),
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        get_member_in_workspace(employee_id, ws_id, db)
        verify_permission(employee_id, ws_id, "ticket:submit", db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT payload_json FROM leave_requests WHERE id = ? AND workspace_id = ?",
            (request_id, ws_id),
        ).fetchone()
        if not row:
            db.rollback()
            raise HTTPException(status_code=404, detail="Leave request not found in workspace")
        request = json.loads(row["payload_json"])
        if request["employeeId"] != employee_id:
            db.rollback()
            raise HTTPException(status_code=403, detail="Only the employee can cancel this request")
        if request["status"] not in ("pending", "approved"):
            db.rollback()
            raise HTTPException(status_code=409, detail="This leave request can no longer be cancelled")
        request.update(status="cancelled", updatedAt=utc_now_iso())
        db.execute(
            "UPDATE leave_requests SET payload_json = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
            (json.dumps(request, ensure_ascii=False), request["updatedAt"], request_id, ws_id),
        )
        db.commit()
        return request

    @app.post("/api/workspaces/{ws_id}/leave-requests/{request_id}/decision")
    def decide_leave_request(
        ws_id: str,
        request_id: str,
        body: LeaveDecisionPayload,
        db: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        ensure_workspace(ws_id, db)
        manager = get_member_in_workspace(body.managerId, ws_id, db)
        verify_permission(body.managerId, ws_id, "ticket:approve", db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT payload_json FROM leave_requests WHERE id = ? AND workspace_id = ?",
            (request_id, ws_id),
        ).fetchone()
        if not row:
            db.rollback()
            raise HTTPException(404, detail="Leave request not found in workspace")
        request = json.loads(row["payload_json"])
        if request["status"] != "pending":
            db.rollback()
            raise HTTPException(409, detail="Leave request has already been decided")
        employee = db.execute(
            "SELECT manager_id FROM members WHERE id = ? AND workspace_id = ?",
            (request["employeeId"], ws_id),
        ).fetchone()
        assigned_manager_id = request.get("assignedManagerId")
        if assigned_manager_id is None and employee:
            assigned_manager_id = employee["manager_id"]
        role_rows = db.execute(
            "SELECT id, permissions_json FROM roles WHERE workspace_id = ?",
            (ws_id,),
        ).fetchall()
        manager_permissions = {
            permission
            for role in role_rows
            if role["id"] in manager["roleIds"]
            for permission in json.loads(role["permissions_json"])
        }
        if assigned_manager_id != body.managerId and "org:admin" not in manager_permissions:
            db.rollback()
            raise HTTPException(403, detail="Only the employee's manager can decide this request")
        if not body.decisionNote.strip():
            db.rollback()
            raise HTTPException(422, detail="decisionNote is required")
        request.update(
            status=body.decision,
            managerId=manager["id"],
            managerName=manager["name"],
            assignedManagerId=assigned_manager_id,
            decisionNote=body.decisionNote.strip(),
            updatedAt=utc_now_iso(),
        )
        db.execute(
            "UPDATE leave_requests SET payload_json = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
            (json.dumps(request, ensure_ascii=False), request["updatedAt"], request_id, ws_id),
        )
        db.commit()
        return request

    frontend = Path(__file__).resolve().parents[2] / "frontend"
    if frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="studio")

    return app


app = create_app(os.environ.get("ORGFLOW_DB_PATH"))
