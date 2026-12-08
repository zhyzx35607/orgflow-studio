"""通过运行中的 OrgFlow FastAPI 服务验证会议行动项和纪要导出。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

DEFAULT_STATE_FILE = Path(__file__).resolve().parents[2] / ".meeting-actions-smoke-state.json"


def api_base_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    return base if base.endswith("/api") else f"{base}/api"


def request_api(url: str, method: str = "GET", payload: dict[str, Any] | None = None) -> Any:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=15) as response:
            raw = response.read().decode("utf-8")
            if response.headers.get_content_type() == "application/json":
                return json.loads(raw)
            return raw
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"请求 {url} 返回 HTTP {exc.code}：{detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"无法连接到 {url}：{exc.reason}") from exc


def verify_export(api_base: str, state: dict[str, Any]) -> None:
    workspace_id = quote(state["workspaceId"], safe="")
    meeting_id = quote(state["meetingId"], safe="")
    meeting_url = f"{api_base}/workspaces/{workspace_id}/meetings/{meeting_id}"
    meeting = request_api(meeting_url)
    action = next(
        (item for item in meeting.get("actions", []) if item["id"] == state["actionId"]),
        None,
    )
    if not action or action["status"] != "completed":
        raise RuntimeError("保存的会议行动项不存在或尚未完成。")
    if action["assigneeId"] != state["assigneeId"]:
        raise RuntimeError("保存的行动项负责人与预期不符。")

    markdown = request_api(f"{meeting_url}/export.md")
    expected = [
        f"# {state['title']}",
        state["sourcePassage"],
        "## Completed actions",
        f"- [x] {action['title']}",
    ]
    if any(fragment not in markdown for fragment in expected):
        raise RuntimeError("导出的 Markdown 缺少已保存的会议纪要或已完成行动项。")
    print(f"已验证会议 {state['meetingId']} 的持久化内容和 Markdown 导出。")


def create_and_complete(api_base: str, workspace_id: str, actor_id: str, assignee_id: str) -> dict[str, Any]:
    today = date.today()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    title = f"Meeting Actions smoke {stamp}"
    passage = "Confirm the integration checklist before rollout."
    meeting = request_api(
        f"{api_base}/workspaces/{quote(workspace_id, safe='')}/meetings",
        "POST",
        {
            "title": title,
            "meetingDate": today.isoformat(),
            "notes": f"Rollout follow-up:\n{passage}",
            "createdBy": actor_id,
        },
    )
    meeting_id = meeting["id"]
    meeting_path = (
        f"{api_base}/workspaces/{quote(workspace_id, safe='')}/meetings/"
        f"{quote(meeting_id, safe='')}"
    )
    action = request_api(
        f"{meeting_path}/actions",
        "POST",
        {
            "title": "Confirm integration checklist",
            "assigneeId": assignee_id,
            "dueDate": (today + timedelta(days=7)).isoformat(),
            "sourcePassage": passage,
            "actorId": actor_id,
        },
    )
    action_list_url = (
        f"{api_base}/workspaces/{quote(workspace_id, safe='')}/meeting-actions?"
        f"{urlencode({'assigneeId': assignee_id})}"
    )
    assigned_actions = request_api(action_list_url)
    if not any(item["id"] == action["id"] for item in assigned_actions):
        raise RuntimeError("新行动项未出现在负责人的行动项列表中。")

    action_url = f"{api_base}/workspaces/{quote(workspace_id, safe='')}/meeting-actions/{quote(action['id'], safe='')}"
    completed_action = request_api(
        action_url,
        "PATCH",
        {"actorId": assignee_id, "status": "completed"},
    )
    if completed_action["status"] != "completed" or not completed_action["completedAt"]:
        raise RuntimeError("负责人没有成功完成行动项。")

    state = {
        "workspaceId": workspace_id,
        "meetingId": meeting_id,
        "actionId": action["id"],
        "assigneeId": assignee_id,
        "title": title,
        "sourcePassage": passage,
    }
    verify_export(api_base, state)
    return state


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="通过运行中的 OrgFlow API 验证会议行动项持久化。")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("ORGFLOW_URL"),
        help="OrgFlow 服务地址，例如 http://localhost:8000 或 http://localhost:8000/api。",
    )
    parser.add_argument("--workspace-id", default="ws_nebula", help="工作空间编号（默认：ws_nebula）。")
    parser.add_argument("--actor-id", default="mem_lin", help="创建会议的成员编号（默认：mem_lin）。")
    parser.add_argument("--assignee-id", default="mem_zhou", help="负责人编号（默认：mem_zhou）。")
    parser.add_argument("--state-file", type=Path, default=DEFAULT_STATE_FILE, help="--verify-last 使用的状态文件。")
    parser.add_argument(
        "--verify-last",
        action="store_true",
        help="重启 API 后验证上次创建的会议及导出内容。",
    )
    args = parser.parse_args()
    if not args.base_url:
        parser.error("请通过 --base-url 或 ORGFLOW_URL 提供 OrgFlow 服务地址。")
    return args


def main() -> int:
    args = parse_args()
    api_base = api_base_url(args.base_url)
    try:
        if args.verify_last:
            state = json.loads(args.state_file.read_text(encoding="utf-8"))
            verify_export(api_base, state)
        else:
            state = create_and_complete(api_base, args.workspace_id, args.actor_id, args.assignee_id)
            args.state_file.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            print(f"重启 API 后使用 --verify-last 再次运行以验证数据持久化：{args.state_file}")
    except (OSError, KeyError, json.JSONDecodeError, RuntimeError) as exc:
        print(f"会议行动项 smoke 验证失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
