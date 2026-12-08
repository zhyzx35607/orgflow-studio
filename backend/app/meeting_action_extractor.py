"""Optional OpenAI-compatible extraction for meeting follow-up candidates."""

from __future__ import annotations

import json
import os
import re
from datetime import date
from typing import Any

import httpx


class MeetingActionExtractionError(ValueError):
    """The configured model did not return usable meeting action candidates."""


def extract_meeting_actions(
    notes: str,
    meeting_date: date,
    members: list[dict[str, Any]],
) -> dict[str, Any]:
    """Extract action candidates while requiring citations into the source notes.

    Owner and date suggestions stay nullable unless the exact owner or ISO date is
    present in the cited passage. User confirmation remains required either way.
    """
    base_url = os.environ.get("ORGFLOW_LLM_BASE_URL", "").rstrip("/")
    if not base_url:
        return {
            "configured": False,
            "message": "未配置语言模型，请使用手工选句整理行动项。",
            "actions": [],
        }
    if not notes.strip():
        return {"configured": True, "message": "纪要正文为空。", "actions": []}

    roster = [{"id": member["id"], "name": member["name"]} for member in members]
    response = httpx.post(
        f"{base_url}/chat/completions",
        headers={
            "Authorization": f"Bearer {os.environ['ORGFLOW_LLM_API_KEY']}"
        } if os.environ.get("ORGFLOW_LLM_API_KEY") else {},
        json={
            "model": os.environ.get("ORGFLOW_LLM_MODEL", "gpt-4o-mini"),
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "从会议纪要中提取需要后续执行的行动项。只返回 JSON 对象，格式为 "
                        "{\"actions\":[{\"title\":字符串,\"sourcePassage\":原文连续片段,"
                        "\"assigneeId\":成员 ID 或 null,\"dueDate\":YYYY-MM-DD 或 null}]}。"
                        "每条 sourcePassage 必须逐字来自纪要正文。只在原文明确提到名单中的成员时填写其 ID；"
                        "只在原文明确写出 YYYY-MM-DD 日期时填写日期。不得推断负责人或截止日期，其他情况填 null。"
                        "不要把一般讨论、决定或摘要写成行动项。"
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "meetingDate": meeting_date.isoformat(),
                            "members": roster,
                            "notes": notes,
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
        },
        timeout=20,
    )
    response.raise_for_status()
    try:
        content = response.json()["choices"][0]["message"]["content"]
        result = json.loads(content) if isinstance(content, str) else content
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise MeetingActionExtractionError("模型未返回有效的行动项 JSON。") from exc
    if not isinstance(result, dict) or not isinstance(result.get("actions"), list):
        raise MeetingActionExtractionError("模型响应缺少 actions 列表。")

    members_by_id = {member["id"]: member for member in members}
    iso_date = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)")
    actions = []
    for item in result["actions"]:
        if not isinstance(item, dict):
            continue
        title = item.get("title")
        passage = item.get("sourcePassage")
        if not isinstance(title, str) or not title.strip() or not isinstance(passage, str):
            continue
        passage = passage.strip()
        if not passage or passage not in notes:
            continue

        assignee_id = item.get("assigneeId")
        if (not isinstance(assignee_id, str)
                or assignee_id not in members_by_id
                or members_by_id[assignee_id]["name"] not in passage):
            assignee_id = None

        due_date = item.get("dueDate")
        explicit_dates = iso_date.findall(passage)
        if (not isinstance(due_date, str) or due_date not in explicit_dates
                or not _is_iso_date(due_date)):
            due_date = None

        actions.append({
            "title": title.strip(),
            "sourcePassage": passage,
            "assigneeId": assignee_id,
            "dueDate": due_date,
        })

    return {
        "configured": True,
        "message": f"模型整理出 {len(actions)} 条行动项，请逐条核对并确认。",
        "actions": actions,
    }


def _is_iso_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True
