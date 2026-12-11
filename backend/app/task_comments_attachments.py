"""SQLite helpers for comments and file attachments on project tasks."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

ATTACHMENT_EXTENSIONS = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".txt", ".md", ".csv", ".rtf", ".odt", ".ods", ".odp",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".avif",
}
MAX_ATTACHMENT_SIZE = 25 * 1024 * 1024


def init_task_comments_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS task_comments (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            author_id TEXT NOT NULL,
            author_name TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS task_comments_task_time
            ON task_comments (workspace_id, task_id, created_at, id);

        CREATE TABLE IF NOT EXISTS task_comment_reads (
            workspace_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            member_id TEXT NOT NULL,
            last_read_at TEXT NOT NULL,
            PRIMARY KEY (workspace_id, task_id, member_id)
        );

        CREATE TABLE IF NOT EXISTS task_attachments (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            uploader_id TEXT NOT NULL,
            uploader_name TEXT NOT NULL,
            file_name TEXT NOT NULL,
            media_type TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            content BLOB NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS task_attachments_task_time
            ON task_attachments (workspace_id, task_id, created_at, id);
        """
    )
    conn.commit()


def comment_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "workspaceId": row["workspace_id"],
        "taskId": row["task_id"],
        "authorId": row["author_id"],
        "authorName": row["author_name"],
        "content": row["content"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def attachment_from_row(row: sqlite3.Row, download_url: str) -> dict[str, Any]:
    return {
        "id": row["id"],
        "workspaceId": row["workspace_id"],
        "taskId": row["task_id"],
        "uploaderId": row["uploader_id"],
        "uploaderName": row["uploader_name"],
        "fileName": row["file_name"],
        "contentType": row["media_type"],
        "size": row["size_bytes"],
        "createdAt": row["created_at"],
        "downloadUrl": download_url,
    }


def safe_attachment_name(filename: str | None) -> str:
    name = Path((filename or "").replace("\\", "/")).name.strip()
    name = "".join(char for char in name if char >= " " and char != "\x7f")
    return name[:255]
