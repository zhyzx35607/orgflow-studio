"""在隔离数据库中验证 OrgFlow 真实 FastAPI 任务接口。"""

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
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
MEETING_ID = "meeting_seed_nebula"
ACTOR_ID = "mem_lin"
SOURCE_PASSAGE = "复盘试点发布情况。"
TASK_TITLE = "核对试点发布复盘结论"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def start_backend(port: int, db_path: Path, temp_dir: Path, log_path: Path) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env["ORGFLOW_DB_PATH"] = str(db_path)
    env["TMPDIR"] = str(temp_dir)
    python_paths = [str(ROOT)]
    if env.get("PYTHONPATH"):
        python_paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(python_paths)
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


def stop_backend(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            process.terminate()
        else:
            os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            if os.name == "nt":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)


def wait_for_backend(base_url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 45
    last_error = "尚未收到健康检查响应"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"FastAPI 服务提前退出（退出码 {process.returncode}），日志文件：{log_path}"
            )
        try:
            with urlopen(f"{base_url}/api/health", timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if payload.get("status") == "ok":
                return
            last_error = "健康检查返回非预期状态"
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            last_error = type(exc).__name__
        time.sleep(0.25)
    raise RuntimeError(f"FastAPI 服务未能启动（{last_error}），日志文件：{log_path}")


def api_request(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = Request(url, data=body, headers=headers, method=method)
    print(f"请求：{method} {request.full_url}")
    if payload is not None:
        print(f"请求体：{json.dumps(payload, ensure_ascii=False, sort_keys=True)}")
    try:
        with urlopen(request, timeout=15) as response:
            response_payload = json.loads(response.read().decode("utf-8"))
            if isinstance(response_payload, list):
                print(f"响应：HTTP {response.status}，列表共 {len(response_payload)} 条")
                return response.status, response_payload
            print(
                f"响应：HTTP {response.status} "
                f"{json.dumps(response_payload, ensure_ascii=False, sort_keys=True)}"
            )
            return response.status, response_payload
    except HTTPError as exc:
        raise RuntimeError(f"{method} {request.full_url} 返回 HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"{method} {request.full_url} 请求失败（{type(exc.reason).__name__}）") from exc


def assert_task(task: Any, task_id: str, status: str, source: str) -> None:
    if not isinstance(task, dict):
        raise RuntimeError(f"{source}没有返回任务对象")
    if task.get("id") != task_id:
        raise RuntimeError(f"{source}返回的任务 ID 不匹配")
    if task.get("title") != TASK_TITLE:
        raise RuntimeError(f"{source}返回的任务名称不匹配")
    if task.get("status") != status:
        raise RuntimeError(f"{source}返回的任务状态不匹配")


def run_smoke(base_url: str) -> None:
    task_url = f"{base_url}/api/workspaces/{WORKSPACE_ID}/tasks"
    create_url = f"{base_url}/api/workspaces/{WORKSPACE_ID}/meetings/{MEETING_ID}/tasks"
    due_date = (date.today() + timedelta(days=7)).isoformat()
    status_code, created_response = api_request(
        create_url,
        method="POST",
        payload={
            "actorId": ACTOR_ID,
            "tasks": [
                {
                    "title": TASK_TITLE,
                    "assigneeId": ACTOR_ID,
                    "dueDate": due_date,
                    "sourcePassage": SOURCE_PASSAGE,
                }
            ],
        },
    )
    if status_code != 201:
        raise RuntimeError(f"创建任务返回 HTTP {status_code}，预期为 HTTP 201")
    created_tasks = created_response.get("created") if isinstance(created_response, dict) else None
    if not isinstance(created_tasks, list) or len(created_tasks) != 1:
        raise RuntimeError("创建接口没有返回且仅返回一条任务")
    created_task = created_tasks[0]
    task_id = created_task.get("id") if isinstance(created_task, dict) else None
    if not isinstance(task_id, str) or not task_id:
        raise RuntimeError("创建接口没有返回有效任务 ID")
    assert_task(created_task, task_id, "open", "创建接口")

    status_code, listed_tasks = api_request(task_url)
    if status_code != 200 or not isinstance(listed_tasks, list):
        raise RuntimeError(f"任务列表接口返回 HTTP {status_code} 或非列表数据")
    listed_task = next((task for task in listed_tasks if task.get("id") == task_id), None)
    assert_task(listed_task, task_id, "open", "任务列表接口")
    print(f"列表命中任务：{json.dumps(listed_task, ensure_ascii=False, sort_keys=True)}")

    detail_url = f"{task_url}/{quote(task_id, safe='')}"
    status_code, detail_task = api_request(detail_url)
    if status_code != 200:
        raise RuntimeError(f"任务详情接口返回 HTTP {status_code}，预期为 HTTP 200")
    assert_task(detail_task, task_id, "open", "任务详情接口")
    print(f"OrgFlow CI 恢复烟测通过：已创建并核验任务“{TASK_TITLE}”（ID：{task_id}，状态：open）。")


def main() -> None:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="orgflow-ci-recovery-", dir=temp_root) as temporary_path:
        temp_dir = Path(temporary_path)
        db_path = temp_dir / "orgflow.sqlite3"
        log_path = temp_dir / "uvicorn.log"
        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        process = start_backend(port, db_path, temp_dir, log_path)
        try:
            wait_for_backend(base_url, process, log_path)
            run_smoke(base_url)
        finally:
            stop_backend(process)


if __name__ == "__main__":
    main()
