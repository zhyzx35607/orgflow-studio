"""Exercise Meeting Actions through a running OrgFlow FastAPI service."""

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
        raise RuntimeError(f"{method} {url} returned HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Could not reach {url}: {exc.reason}") from exc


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
        raise RuntimeError("The saved meeting action is missing or was not completed")
    if action["assigneeId"] != state["assigneeId"]:
        raise RuntimeError("The saved action has a different assignee")

    markdown = request_api(f"{meeting_url}/export.md")
    expected = [
        f"# {state['title']}",
        state["sourcePassage"],
        "## Completed actions",
        f"- [x] {action['title']}",
    ]
    if any(fragment not in markdown for fragment in expected):
        raise RuntimeError("The exported Markdown is missing saved meeting or completed-action data")
    print(f"Verified persisted meeting {state['meetingId']} and completed Markdown export")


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
        raise RuntimeError("The new action was not returned in the assignee's action list")

    action_url = f"{api_base}/workspaces/{quote(workspace_id, safe='')}/meeting-actions/{quote(action['id'], safe='')}"
    completed_action = request_api(
        action_url,
        "PATCH",
        {"actorId": assignee_id, "status": "completed"},
    )
    if completed_action["status"] != "completed" or not completed_action["completedAt"]:
        raise RuntimeError("The action was not completed by its assignee")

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
    parser = argparse.ArgumentParser(description="Smoke test Meeting Actions against a running OrgFlow API")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("ORGFLOW_URL"),
        help="OrgFlow URL, for example http://localhost:8000 or http://localhost:8000/api",
    )
    parser.add_argument("--workspace-id", default="ws_nebula")
    parser.add_argument("--actor-id", default="mem_lin")
    parser.add_argument("--assignee-id", default="mem_zhou")
    parser.add_argument("--state-file", type=Path, default=DEFAULT_STATE_FILE)
    parser.add_argument(
        "--verify-last",
        action="store_true",
        help="Verify the last smoke meeting after restarting the API process",
    )
    args = parser.parse_args()
    if not args.base_url:
        parser.error("provide --base-url or set ORGFLOW_URL")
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
            print(f"Restart the API, then rerun with --verify-last to confirm persistence ({args.state_file})")
    except (OSError, KeyError, json.JSONDecodeError, RuntimeError) as exc:
        print(f"Meeting Actions smoke failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
