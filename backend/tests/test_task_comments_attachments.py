from pathlib import Path

from app.main import create_app
from fastapi.testclient import TestClient


def test_task_comments_and_attachments_persist_and_update_task_counts(tmp_path: Path) -> None:
    database = tmp_path / "task-comments.sqlite3"
    client = TestClient(create_app(str(database)))
    meeting = client.post(
        "/api/workspaces/ws_nebula/meetings",
        json={
            "title": "任务上下文",
            "meetingDate": "2026-12-10",
            "notes": "整理上线清单。",
            "createdBy": "mem_lin",
        },
    ).json()
    task = client.post(
        f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/tasks",
        json={
            "actorId": "mem_lin",
            "tasks": [
                {
                    "title": "整理上线清单",
                    "assigneeId": "mem_lin",
                    "dueDate": "2026-12-15",
                    "sourcePassage": "整理上线清单。",
                }
            ],
        },
    ).json()["created"][0]
    task_url = f"/api/workspaces/ws_nebula/tasks/{task['id']}"
    comments_url = f"{task_url}/comments"
    attachments_url = f"{task_url}/attachments"
    task_list_url = "/api/workspaces/ws_nebula/tasks?actorId=mem_lin"
    listed_task = next(item for item in client.get(task_list_url).json() if item["id"] == task["id"])
    assert listed_task["latestCommentAt"] is None

    first = client.post(comments_url, json={"actorId": "mem_lin", "content": "先核对清单。"})
    second = client.post(comments_url, json={"actorId": "mem_chen", "content": "我来补充发布步骤。"})
    assert first.status_code == second.status_code == 201
    first_comment = first.json()
    second_comment = second.json()
    assert first_comment["authorId"] == "mem_lin"
    assert first_comment["authorName"]
    assert second_comment["authorId"] == "mem_chen"
    assert second_comment["authorName"]
    listed_task = next(item for item in client.get(task_list_url).json() if item["id"] == task["id"])
    assert listed_task["latestCommentAt"] == max(
        first_comment["updatedAt"], second_comment["updatedAt"]
    )

    listed_comments = client.get(comments_url).json()["comments"]
    assert [item["id"] for item in listed_comments] == [first_comment["id"], second_comment["id"]]
    assert [item["content"] for item in listed_comments] == [
        "先核对清单。",
        "我来补充发布步骤。",
    ]
    assert [item["createdAt"] for item in listed_comments] == sorted(
        item["createdAt"] for item in listed_comments
    )

    first_comment_url = f"{comments_url}/{first_comment['id']}"
    unauthorized_edit = client.put(
        first_comment_url,
        json={"actorId": "mem_chen", "content": "尝试编辑他人评论。"},
    )
    assert unauthorized_edit.status_code == 403
    unauthorized_delete = client.request(
        "DELETE",
        first_comment_url,
        json={"actorId": "mem_chen"},
    )
    assert unauthorized_delete.status_code == 403

    listed_task = next(item for item in client.get(task_list_url).json() if item["id"] == task["id"])
    assert listed_task["unreadCommentCount"] == 1
    assert client.get(f"{comments_url}?actorId=mem_lin").json()["unreadCount"] == 0
    listed_task = next(item for item in client.get(task_list_url).json() if item["id"] == task["id"])
    assert listed_task["unreadCommentCount"] == 0
    edited = client.put(
        first_comment_url,
        json={"actorId": "mem_lin", "content": "已核对清单。"},
    )
    assert edited.status_code == 200
    assert edited.json()["authorId"] == "mem_lin"
    assert edited.json()["authorName"] == first_comment["authorName"]
    assert edited.json()["createdAt"] == first_comment["createdAt"]
    listed_task = next(item for item in client.get(task_list_url).json() if item["id"] == task["id"])
    assert listed_task["latestCommentAt"] == max(
        edited.json()["updatedAt"], second_comment["updatedAt"]
    )

    uploaded = client.post(
        attachments_url,
        data={"uploaderId": "mem_lin"},
        files={"file": ("上线清单.pdf", b"local attachment", "application/pdf")},
    )
    assert uploaded.status_code == 201
    attachment = uploaded.json()
    assert client.get(attachment["downloadUrl"]).content == b"local attachment"

    client.close()
    refreshed_client = TestClient(create_app(str(database)))
    assert refreshed_client.get(comments_url).json()["comments"][0]["content"] == "已核对清单。"
    task_counts = next(
        item
        for item in refreshed_client.get("/api/workspaces/ws_nebula/tasks").json()
        if item["id"] == task["id"]
    )
    assert task_counts["commentCount"] == 2
    assert task_counts["latestCommentAt"] == max(
        item["updatedAt"] for item in refreshed_client.get(comments_url).json()["comments"]
    )
    assert task_counts["attachmentCount"] == 1
    assert refreshed_client.get(attachment["downloadUrl"]).content == b"local attachment"

    assert refreshed_client.request(
        "DELETE",
        f"{comments_url}/{second.json()['id']}",
        json={"actorId": "mem_chen"},
    ).json() == {"deleted": True}
    assert refreshed_client.delete(
        f"{attachments_url}/{attachment['id']}?uploaderId=mem_lin"
    ).json() == {"deleted": True}
    assert refreshed_client.get(attachments_url).json() == []
