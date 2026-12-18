"""在隔离 FastAPI 服务中验证会议行动项 ICS 导出。"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
ACTOR_ID = "mem_lin"
SOURCE_PASSAGE = "林知夏整理 ICS 导出验证清单。"
ACTION_TITLE = "整理 ICS 导出验证清单"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 60
    last_error: OSError | URLError | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"服务提前退出，日志：{log_path.read_text(errors='replace')}")
        try:
            with urlopen(url, timeout=5):
                return
        except (OSError, URLError) as exc:
            last_error = exc
            time.sleep(0.25)
    raise RuntimeError(
        f"服务未能启动，最后一次请求错误：{last_error!r}，日志：{log_path.read_text(errors='replace')}"
    )


def stop_process(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


def start_backend(port: int, run_dir: Path, log_path: Path) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env["TMPDIR"] = str(run_dir)
    env["ORGFLOW_DB_PATH"] = str(run_dir / "orgflow.sqlite3")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(ROOT / "backend"), str(ROOT), env.get("PYTHONPATH")])
    )
    for key in ("ORGFLOW_LLM_BASE_URL", "ORGFLOW_LLM_API_KEY", "ORGFLOW_LLM_MODEL"):
        env.pop(key, None)
    with log_path.open("wb") as log_file:
        return subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=ROOT / "backend",
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )


def api_request(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> tuple[bytes, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = Request(url, data=body, headers=headers, method=method)
    with urlopen(request, timeout=20) as response:
        return response.read(), response.headers


def api_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body, headers = api_request(url, method, payload)
    if headers.get_content_type() != "application/json":
        raise RuntimeError(f"API 没有返回 JSON：{url}")
    result = json.loads(body.decode("utf-8"))
    if not isinstance(result, dict):
        raise RuntimeError(f"API 返回了非对象 JSON：{url}")
    return result


def assert_export_rejected(url: str, expected_detail: str) -> None:
    try:
        api_request(url)
    except HTTPError as error:
        payload = json.loads(error.read().decode("utf-8"))
        if error.code != 409 or payload.get("detail") != expected_detail:
            raise RuntimeError(f"行动项导出提示不正确：{error.code} {payload!r}") from error
        return
    raise RuntimeError("没有可导出的行动项时，导出请求应返回 409 中文提示")


def verify_export(api_url: str) -> None:
    meetings_url = f"{api_url}/api/workspaces/{WORKSPACE_ID}/meetings"
    notes = f"{SOURCE_PASSAGE} 周牧野确认上线节奏。"
    meeting = api_json(
        meetings_url,
        "POST",
        {
            "title": "行动项 ICS 导出 smoke",
            "meetingDate": date.today().isoformat(),
            "notes": notes,
            "createdBy": ACTOR_ID,
        },
    )
    meeting_id = meeting.get("id")
    if not meeting_id:
        raise RuntimeError(f"创建会议后没有返回会议 ID：{meeting!r}")

    export_url = f"{meetings_url}/{meeting_id}/export/action-items.ics"
    no_actions_detail = "没有带截止日期的行动项可导出为日历。"
    assert_export_rejected(export_url, no_actions_detail)

    undated_action = api_json(
        f"{meetings_url}/{meeting_id}/actions",
        "POST",
        {
            "title": "确认行动项截止时间",
            "assigneeId": ACTOR_ID,
            "sourcePassage": SOURCE_PASSAGE,
            "actorId": ACTOR_ID,
        },
    )
    if undated_action.get("dueDate") is not None:
        raise RuntimeError(f"未指定截止日期的行动项意外包含截止时间：{undated_action!r}")
    assert_export_rejected(export_url, no_actions_detail)

    due_date = date.today() + timedelta(days=7)
    action = api_json(
        f"{meetings_url}/{meeting_id}/actions",
        "POST",
        {
            "title": ACTION_TITLE,
            "assigneeId": ACTOR_ID,
            "dueDate": due_date.isoformat(),
            "sourcePassage": SOURCE_PASSAGE,
            "actorId": ACTOR_ID,
        },
    )
    if action.get("title") != ACTION_TITLE or action.get("assigneeName") != "林知夏":
        raise RuntimeError(f"创建的行动项标题或负责人不正确：{action!r}")
    if action.get("dueDate") != due_date.isoformat():
        raise RuntimeError(f"创建的行动项截止日期不正确：{action!r}")

    calendar_bytes, headers = api_request(export_url)
    calendar = calendar_bytes.decode("utf-8")
    expected_filename = f'meeting-{meeting_id}-action-items.ics'
    if headers.get_content_type() != "text/calendar":
        raise RuntimeError(f"ICS 导出的 Content-Type 不正确：{headers.get('Content-Type')!r}")
    if expected_filename not in headers.get("Content-Disposition", ""):
        raise RuntimeError(f"ICS 附件文件名不正确：{headers.get('Content-Disposition')!r}")
    if not calendar.startswith("BEGIN:VCALENDAR\r\n") or not calendar.endswith("END:VCALENDAR\r\n"):
        raise RuntimeError("ICS 没有完整的 VCALENDAR 与 CRLF 边界")
    if "\n" in calendar.replace("\r\n", "") or "\r" in calendar.replace("\r\n", ""):
        raise RuntimeError("ICS 使用了非 CRLF 换行")

    expected_properties = (
        f"UID:{action['id']}@orgflow-studio\r\n",
        f"DTSTART;VALUE=DATE:{due_date:%Y%m%d}\r\n",
        f"DTEND;VALUE=DATE:{due_date + timedelta(days=1):%Y%m%d}\r\n",
        f"SUMMARY:{ACTION_TITLE}\r\n",
        "DESCRIPTION:负责人：林知夏\r\n",
    )
    if calendar.count("BEGIN:VEVENT\r\n") != 1 or calendar.count("END:VEVENT\r\n") != 1:
        raise RuntimeError("ICS 应只包含新建的一个行动项事件")
    missing_properties = [value for value in expected_properties if value not in calendar]
    if missing_properties:
        raise RuntimeError(f"ICS 缺少行动项属性：{missing_properties!r}")
    print(f"API 通过：无事项与无截止日期中文提示、行动项 ICS 下载（{expected_filename}）。")


def main() -> int:
    temp_parent = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    temp_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="meeting-action-items-ics-", dir=temp_parent) as temporary_dir:
        run_dir = Path(temporary_dir)
        log_path = run_dir / "backend.log"
        process: subprocess.Popen[bytes] | None = None
        try:
            port = free_port()
            api_url = f"http://127.0.0.1:{port}"
            process = start_backend(port, run_dir, log_path)
            wait_for_server(f"{api_url}/api/health", process, log_path)
            verify_export(api_url)
        except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError, URLError, ValueError) as exc:
            print(f"Meeting action items ICS smoke 失败：{exc}", file=sys.stderr)
            if log_path.is_file():
                print(f"backend.log：\n{log_path.read_text(errors='replace')[-6_000:]}", file=sys.stderr)
            return 1
        finally:
            stop_process(process)
    print("Meeting action items ICS smoke 通过；临时数据库、日志和服务已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
