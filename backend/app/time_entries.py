"""Persistence helpers for task-level actual time records."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, date, datetime
from typing import Any


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _now_iso() -> str:
    return _utc_now().isoformat().replace("+00:00", "Z")


def _valid_date(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError) as error:
        raise ValueError("请选择有效日期") from error


def _valid_duration(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 1440:
        raise ValueError("时长须为 1 至 1440 分钟")
    return value


def _entry_for_task(
    conn: sqlite3.Connection,
    workspace_id: str,
    task_id: str,
) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT task.id AS task_id, task.workspace_id, task.meeting_id AS project_id
        FROM (
            SELECT id, workspace_id, meeting_id FROM project_tasks
            UNION ALL
            SELECT id, workspace_id, meeting_id FROM meeting_actions
        ) AS task
        JOIN meetings AS project
          ON project.id = task.meeting_id AND project.workspace_id = task.workspace_id
        WHERE task.id = ? AND task.workspace_id = ?
        """,
        (task_id, workspace_id),
    ).fetchone()
    if row is None:
        raise ValueError("未找到此项目中的任务")
    return row


def _record(
    conn: sqlite3.Connection,
    workspace_id: str,
    entry_id: str,
) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM time_entries WHERE id = ? AND workspace_id = ?",
        (entry_id, workspace_id),
    ).fetchone()
    if row is None:
        raise ValueError("未找到工时记录")
    return row


def _joined_entry(conn: sqlite3.Connection, entry_id: str, workspace_id: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT entry.*, project.title AS project_name,
               task.title AS task_title, member.name AS member_name
        FROM time_entries AS entry
        JOIN meetings AS project
          ON project.id = entry.project_id AND project.workspace_id = entry.workspace_id
        JOIN (
            SELECT id, workspace_id, meeting_id, title FROM project_tasks
            UNION ALL
            SELECT id, workspace_id, meeting_id, title FROM meeting_actions
        ) AS task
          ON task.id = entry.task_id AND task.workspace_id = entry.workspace_id
             AND task.meeting_id = entry.project_id
        JOIN members AS member
          ON member.id = entry.member_id AND member.workspace_id = entry.workspace_id
        WHERE entry.id = ? AND entry.workspace_id = ?
        """,
        (entry_id, workspace_id),
    ).fetchone()
    if row is None:
        raise ValueError("未找到工时记录")
    return _to_dict(row)


def _to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "workspaceId": row["workspace_id"],
        "projectId": row["project_id"],
        "projectName": row["project_name"],
        "taskId": row["task_id"],
        "taskTitle": row["task_title"],
        "memberId": row["member_id"],
        "memberName": row["member_name"],
        "date": row["work_date"],
        "durationMinutes": row["duration_minutes"],
        "description": row["description"],
        "startedAt": row["started_at"],
        "endedAt": row["ended_at"],
        "status": row["status"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def list_time_entries(
    conn: sqlite3.Connection,
    workspace_id: str,
    member_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    project_id: str | None = None,
) -> list[dict[str, Any]]:
    clauses = ["entry.workspace_id = ?"]
    values: list[Any] = [workspace_id]
    if member_id:
        clauses.append("entry.member_id = ?")
        values.append(member_id)
    if start_date:
        clauses.append("entry.work_date >= ?")
        values.append(_valid_date(start_date))
    if end_date:
        clauses.append("entry.work_date <= ?")
        values.append(_valid_date(end_date))
    if project_id:
        clauses.append("entry.project_id = ?")
        values.append(project_id)

    rows = conn.execute(
        f"""
        SELECT entry.*, project.title AS project_name,
               task.title AS task_title, member.name AS member_name
        FROM time_entries AS entry
        JOIN meetings AS project
          ON project.id = entry.project_id AND project.workspace_id = entry.workspace_id
        JOIN (
            SELECT id, workspace_id, meeting_id, title FROM project_tasks
            UNION ALL
            SELECT id, workspace_id, meeting_id, title FROM meeting_actions
        ) AS task
          ON task.id = entry.task_id AND task.workspace_id = entry.workspace_id
             AND task.meeting_id = entry.project_id
        JOIN members AS member
          ON member.id = entry.member_id AND member.workspace_id = entry.workspace_id
        WHERE {' AND '.join(clauses)}
        ORDER BY entry.work_date DESC, entry.created_at DESC, entry.id
        """,
        values,
    ).fetchall()
    return [_to_dict(row) for row in rows]


def summarize_time_entries(
    conn: sqlite3.Connection,
    workspace_id: str,
    member_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Summarize completed actual records by project, member, and task."""
    clauses = ["entry.workspace_id = ?", "entry.status = 'completed'"]
    values: list[Any] = [workspace_id]
    if member_id:
        clauses.append("entry.member_id = ?")
        values.append(member_id)
    if start_date:
        clauses.append("entry.work_date >= ?")
        values.append(_valid_date(start_date))
    if end_date:
        clauses.append("entry.work_date <= ?")
        values.append(_valid_date(end_date))
    if project_id:
        clauses.append("entry.project_id = ?")
        values.append(project_id)

    rows = conn.execute(
        f"""
        SELECT entry.project_id, project.title AS project_name,
               entry.member_id, member.name AS member_name,
               entry.task_id, task.title AS task_title,
               COUNT(*) AS record_count,
               SUM(entry.duration_minutes) AS duration_minutes
        FROM time_entries AS entry
        JOIN meetings AS project
          ON project.id = entry.project_id AND project.workspace_id = entry.workspace_id
        JOIN (
            SELECT id, workspace_id, meeting_id, title FROM project_tasks
            UNION ALL
            SELECT id, workspace_id, meeting_id, title FROM meeting_actions
        ) AS task
          ON task.id = entry.task_id AND task.workspace_id = entry.workspace_id
             AND task.meeting_id = entry.project_id
        JOIN members AS member
          ON member.id = entry.member_id AND member.workspace_id = entry.workspace_id
        WHERE {' AND '.join(clauses)}
        GROUP BY entry.project_id, project.title, entry.member_id, member.name,
                 entry.task_id, task.title
        ORDER BY project.title, member.name, task.title, entry.project_id, entry.member_id, entry.task_id
        """,
        values,
    ).fetchall()
    groups = [
        {
            "projectId": row["project_id"],
            "projectName": row["project_name"],
            "memberId": row["member_id"],
            "memberName": row["member_name"],
            "taskId": row["task_id"],
            "taskTitle": row["task_title"],
            "recordCount": row["record_count"],
            "durationMinutes": row["duration_minutes"],
        }
        for row in rows
    ]
    return {
        "startDate": _valid_date(start_date) if start_date else None,
        "endDate": _valid_date(end_date) if end_date else None,
        "memberId": member_id,
        "projectId": project_id,
        "totalRecords": sum(group["recordCount"] for group in groups),
        "totalMinutes": sum(group["durationMinutes"] for group in groups),
        "groups": groups,
    }


def create_manual_time_entry(
    conn: sqlite3.Connection,
    workspace_id: str,
    actor_id: str,
    task_id: str,
    work_date: str,
    duration_minutes: int,
    description: str,
) -> dict[str, Any]:
    task = _entry_for_task(conn, workspace_id, task_id)
    work_date = _valid_date(work_date)
    duration_minutes = _valid_duration(duration_minutes)
    description = description.strip()
    if not description:
        raise ValueError("请填写工作说明")
    now = _now_iso()
    entry_id = f"time_{uuid.uuid4().hex}"
    conn.execute(
        """
        INSERT INTO time_entries
            (id, workspace_id, project_id, task_id, member_id, work_date,
             duration_minutes, description, started_at, ended_at, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, 'completed', ?, ?)
        """,
        (
            entry_id,
            workspace_id,
            task["project_id"],
            task_id,
            actor_id,
            work_date,
            duration_minutes,
            description,
            now,
            now,
        ),
    )
    conn.commit()
    return _joined_entry(conn, entry_id, workspace_id)


def start_time_entry(
    conn: sqlite3.Connection,
    workspace_id: str,
    actor_id: str,
    task_id: str,
) -> dict[str, Any]:
    task = _entry_for_task(conn, workspace_id, task_id)
    started_at = _now_iso()
    entry_id = f"time_{uuid.uuid4().hex}"
    try:
        conn.execute("BEGIN IMMEDIATE")
        active = conn.execute(
            "SELECT id FROM time_entries WHERE workspace_id = ? AND member_id = ? AND status = 'running'",
            (workspace_id, actor_id),
        ).fetchone()
        if active:
            raise ValueError("请先停止当前计时，再开始另一项任务")
        conn.execute(
            """
            INSERT INTO time_entries
                (id, workspace_id, project_id, task_id, member_id, work_date,
                 duration_minutes, description, started_at, ended_at, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, '', ?, NULL, 'running', ?, ?)
            """,
            (
                entry_id,
                workspace_id,
                task["project_id"],
                task_id,
                actor_id,
                started_at[:10],
                started_at,
                started_at,
                started_at,
            ),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return _joined_entry(conn, entry_id, workspace_id)


def stop_time_entry(
    conn: sqlite3.Connection,
    workspace_id: str,
    actor_id: str,
    entry_id: str,
    description: str,
) -> dict[str, Any]:
    description = description.strip()
    if not description:
        raise ValueError("请填写工作说明")
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = _record(conn, workspace_id, entry_id)
        if row["member_id"] != actor_id:
            raise ValueError("只能停止自己的计时记录")
        if row["status"] != "running":
            raise ValueError("此记录已经停止计时")

        ended = _utc_now()
        started_at = row["started_at"]
        started = datetime.fromisoformat(
            f"{started_at.removesuffix('Z')}+00:00" if started_at.endswith("Z") else started_at,
        )
        elapsed_seconds = (ended - started).total_seconds()
        elapsed_minutes = max(1, int(elapsed_seconds / 60 + 0.5))
        ended_at = ended.isoformat().replace("+00:00", "Z")
        update = conn.execute(
            """
            UPDATE time_entries
            SET work_date = ?, duration_minutes = ?, description = ?, ended_at = ?,
                status = 'completed', updated_at = ?
            WHERE id = ? AND workspace_id = ? AND member_id = ? AND status = 'running'
            """,
            (started.date().isoformat(), elapsed_minutes, description, ended_at, ended_at, entry_id, workspace_id, actor_id),
        )
        if update.rowcount == 0:
            raise ValueError("此记录已停止或已删除")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return _joined_entry(conn, entry_id, workspace_id)


def update_time_entry(
    conn: sqlite3.Connection,
    workspace_id: str,
    actor_id: str,
    entry_id: str,
    work_date: str,
    duration_minutes: int,
    description: str,
) -> dict[str, Any]:
    row = _record(conn, workspace_id, entry_id)
    if row["member_id"] != actor_id:
        raise ValueError("只能修改自己的工时记录")
    if row["status"] != "completed":
        raise ValueError("请先停止计时，再修改记录")
    work_date = _valid_date(work_date)
    duration_minutes = _valid_duration(duration_minutes)
    description = description.strip()
    if not description:
        raise ValueError("请填写工作说明")
    now = _now_iso()
    conn.execute(
        """
        UPDATE time_entries
        SET work_date = ?, duration_minutes = ?, description = ?, updated_at = ?
        WHERE id = ? AND workspace_id = ? AND member_id = ? AND status = 'completed'
        """,
        (work_date, duration_minutes, description, now, entry_id, workspace_id, actor_id),
    )
    conn.commit()
    return _joined_entry(conn, entry_id, workspace_id)


def delete_time_entry(
    conn: sqlite3.Connection,
    workspace_id: str,
    actor_id: str,
    entry_id: str,
) -> None:
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = _record(conn, workspace_id, entry_id)
        if row["member_id"] != actor_id:
            raise ValueError("只能删除自己的工时记录")
        if row["status"] != "completed":
            raise ValueError("请先停止计时，再删除记录")
        conn.execute(
            "DELETE FROM time_entries WHERE id = ? AND workspace_id = ? AND member_id = ? AND status = 'completed'",
            (entry_id, workspace_id, actor_id),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
