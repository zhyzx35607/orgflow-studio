"""通过真实 FastAPI 服务验证工作流模板创建、启动、隔离与重启持久化。"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
ACTOR_ID = "mem_lin"
SOURCE_WORKFLOW_ID = "wf_capex_approval"
TEMPLATE_NAME = "工作流模板启动 smoke"
UPDATED_COPY_NAME = "工作流模板独立副本 smoke（已编辑）"
UPDATED_NODE_NAME = "工作流模板副本节点 smoke 已编辑"


@dataclass
class ApiResponse:
    status: int
    body: Any


class SmokeFailure(RuntimeError):
    pass


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def start_backend(api_port: int, db_path: Path, log_path: Path) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env["ORGFLOW_DB_PATH"] = str(db_path)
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
                str(api_port),
            ],
            cwd=ROOT / "backend",
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )


def stop_backend(process: subprocess.Popen[bytes] | None) -> None:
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


def wait_for_health(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 60
    last_error: OSError | URLError | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise SmokeFailure(f"后端提前退出，日志：{log_path.read_text(errors='replace')}")
        try:
            with urlopen(url, timeout=5) as response:
                if response.status == 200:
                    return
        except (OSError, URLError) as exc:
            last_error = exc
            time.sleep(0.25)
    raise SmokeFailure(
        f"后端未能启动，最后一次请求错误：{last_error!r}，日志：{log_path.read_text(errors='replace')}"
    )


def api_request(
    base_url: str,
    path: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> ApiResponse:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request_headers = {"Content-Type": "application/json"} if body is not None else {}
    if headers:
        request_headers.update(headers)
    request = Request(f"{base_url}{path}", data=body, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=20) as response:
            raw = response.read().decode("utf-8")
            result = ApiResponse(response.status, json.loads(raw) if raw else None)
    except HTTPError as response:
        raw = response.read().decode("utf-8", errors="replace")
        try:
            response_body = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            response_body = raw
        result = ApiResponse(response.code, response_body)
    print(f"{method} {path} -> {result.status}")
    return result


def actor_headers() -> dict[str, str]:
    return {"X-Actor-Id": ACTOR_ID}


def expect_status(response: ApiResponse, expected: int, context: str) -> Any:
    if response.status != expected:
        raise SmokeFailure(
            f"{context}应返回 HTTP {expected}，实际 {response.status}：{response.body!r}"
        )
    return response.body


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def snapshot_workflows(base_url: str) -> dict[str, dict[str, Any]]:
    snapshot = expect_status(
        api_request(base_url, f"/workspaces/{WORKSPACE_ID}/snapshot"),
        200,
        "读取工作区快照",
    )
    return {workflow["id"]: workflow for workflow in snapshot.get("workflows", [])}


def workflow_template_path(template_id: str | None = None) -> str:
    path = f"/workspaces/{WORKSPACE_ID}/workflow-templates"
    return f"{path}/{template_id}" if template_id else path


def template_definition(template: dict[str, Any]) -> dict[str, Any]:
    for key in ("workflow", "workflowDefinition", "definition"):
        value = template.get(key)
        if isinstance(value, dict) and isinstance(value.get("nodes"), list):
            return value
    if isinstance(template.get("nodes"), list):
        return template
    raise SmokeFailure(f"工作流模板响应缺少可验证的流程定义：{template!r}")


def workflow_content(workflow: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in workflow.items()
        if key not in {"id", "workspaceId", "version"}
    }


def get_template(base_url: str, template_id: str) -> dict[str, Any]:
    listed = expect_status(
        api_request(base_url, workflow_template_path()), 200, "读取工作流模板列表"
    )
    if not isinstance(listed, list):
        raise SmokeFailure(f"工作流模板列表应为数组：{listed!r}")
    template = next((item for item in listed if item.get("id") == template_id), None)
    if template is None:
        raise SmokeFailure(f"工作流模板列表中找不到模板 {template_id!r}")
    return template


def assert_source_and_template_unchanged(
    base_url: str,
    source_original: dict[str, Any],
    template_id: str,
    template_original: dict[str, Any],
) -> None:
    workflows = snapshot_workflows(base_url)
    source = workflows.get(SOURCE_WORKFLOW_ID)
    require(source is not None, "工作区快照中来源工作流已丢失")
    require(source == source_original, "编辑副本后来源工作流发生变化")

    template = get_template(base_url, template_id)
    require(template == template_original, "编辑副本后模板定义或元数据发生变化")
    require(
        workflow_content(template_definition(template)) == workflow_content(source_original),
        "模板流程定义与来源工作流不一致",
    )


def run_smoke(base_url: str) -> tuple[str, str]:
    workflows = snapshot_workflows(base_url)
    source = workflows.get(SOURCE_WORKFLOW_ID)
    require(source is not None, f"工作区缺少来源工作流 {SOURCE_WORKFLOW_ID}")
    require(source.get("workspaceId") == WORKSPACE_ID, "来源工作流不属于目标工作区")
    require(source.get("formSchemaId") == "schema_capex_procure", "来源工作流表单 Schema 不符")
    source_nodes = {node.get("id"): node for node in source.get("nodes", [])}
    required_node_ids = {
        "node_start",
        "node_dept_lead",
        "node_tech_scm_countersign",
        "node_amount_gateway",
        "node_cfo_final",
        "node_end",
    }
    require(required_node_ids <= source_nodes.keys(), "来源工作流缺少预期的种子节点")
    source_original = json.loads(json.dumps(source, ensure_ascii=False))

    created_template = expect_status(
        api_request(
            base_url,
            workflow_template_path(),
            method="POST",
            payload={
                "actorId": ACTOR_ID,
                "sourceWorkflowId": SOURCE_WORKFLOW_ID,
                "name": TEMPLATE_NAME,
            },
            headers=actor_headers(),
        ),
        201,
        "将来源工作流保存为模板",
    )
    template_id = created_template.get("id")
    require(bool(template_id), f"模板保存响应缺少 id：{created_template!r}")
    template_original = get_template(base_url, template_id)
    require(template_original == created_template, "模板创建响应与模板列表记录不一致")
    require(
        workflow_content(template_definition(template_original)) == workflow_content(source_original),
        "保存后的模板没有保留来源工作流定义",
    )

    launched = expect_status(
        api_request(
            base_url,
            f"{workflow_template_path(template_id)}/launch",
            method="POST",
            payload={"actorId": ACTOR_ID, "name": source["name"]},
            headers=actor_headers(),
        ),
        201,
        "从模板启动独立工作流副本",
    )
    copy = launched.get("workflow", launched) if isinstance(launched, dict) else launched
    require(isinstance(copy, dict), f"模板启动响应缺少工作流：{launched!r}")
    copy_id = copy.get("id")
    require(bool(copy_id) and copy_id != SOURCE_WORKFLOW_ID, "模板启动没有创建独立工作流 ID")
    require(copy.get("workspaceId") == WORKSPACE_ID, "启动的工作流副本不属于目标工作区")
    require(
        workflow_content(copy) == workflow_content(source_original),
        "启动的工作流副本与来源工作流定义不一致",
    )

    edited_copy = json.loads(json.dumps(copy, ensure_ascii=False))
    edited_copy["name"] = UPDATED_COPY_NAME
    edited_nodes = edited_copy.get("nodes", [])
    editable_node = next(
        (node for node in edited_nodes if node.get("id") == "node_dept_lead"), None
    )
    require(editable_node is not None, "工作流副本缺少可编辑的部门主管节点")
    editable_node["name"] = UPDATED_NODE_NAME
    saved_copy = expect_status(
        api_request(
            base_url,
            "/workspaces/" + WORKSPACE_ID + "/workflows",
            method="POST",
            payload=edited_copy,
            headers=actor_headers(),
        ),
        200,
        "保存名称与单个节点已修改的工作流副本",
    )
    require(saved_copy.get("id") == copy_id, "保存编辑后的工作流时副本 ID 发生变化")
    require(saved_copy.get("name") == UPDATED_COPY_NAME, "工作流副本名称未保存")
    require(
        workflow_content(saved_copy) == workflow_content(edited_copy),
        "工作流副本除名称和指定节点外还发生了额外变化",
    )
    saved_nodes = {node.get("id"): node for node in saved_copy.get("nodes", [])}
    require(
        saved_nodes.get("node_dept_lead", {}).get("name") == UPDATED_NODE_NAME,
        "工作流副本节点修改未保存",
    )
    require(
        sum(
            1
            for node in saved_copy.get("nodes", [])
            if node.get("name") != source_nodes[node.get("id")].get("name")
        )
        == 1,
        "工作流副本中被修改的节点数不等于一",
    )
    assert_source_and_template_unchanged(
        base_url, source_original, template_id, template_original
    )
    return template_id, copy_id


def verify_after_restart(
    base_url: str,
    template_id: str,
    copy_id: str,
    source_original: dict[str, Any],
    template_original: dict[str, Any],
) -> None:
    workflows = snapshot_workflows(base_url)
    source = workflows.get(SOURCE_WORKFLOW_ID)
    copy = workflows.get(copy_id)
    require(source == source_original, "重启后来源工作流未独立持久化")
    require(copy is not None, "重启后找不到模板启动的工作流副本")
    require(copy.get("name") == UPDATED_COPY_NAME, "重启后工作流副本名称未持久化")
    copy_nodes = {node.get("id"): node for node in copy.get("nodes", [])}
    require(
        copy_nodes.get("node_dept_lead", {}).get("name") == UPDATED_NODE_NAME,
        "重启后工作流副本节点修改未持久化",
    )
    require(copy_id != SOURCE_WORKFLOW_ID, "重启后副本与来源工作流 ID 相同")
    template = get_template(base_url, template_id)
    require(template == template_original, "重启后模板没有独立持久化或内容发生变化")
    require(
        workflow_content(template_definition(template)) == workflow_content(source_original),
        "重启后模板定义与来源工作流不一致",
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="启动隔离的 FastAPI 后端并验证工作流模板启动、编辑隔离和重启持久化。"
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="运行结束后删除本次创建的临时数据库和日志（失败时也清理）",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    temp_root = ROOT / ".tmp"
    temp_root.mkdir(exist_ok=True)
    artifact_dir = Path(tempfile.mkdtemp(prefix="workflow-template-launch-", dir=temp_root))
    db_path = artifact_dir / "orgflow.sqlite3"
    api_port = free_port()
    api_base = f"http://127.0.0.1:{api_port}/api"
    process: subprocess.Popen[bytes] | None = None
    log_paths = [artifact_dir / "backend-first-run.log", artifact_dir / "backend-after-restart.log"]
    success = False
    try:
        process = start_backend(api_port, db_path, log_paths[0])
        wait_for_health(f"{api_base}/health", process, log_paths[0])
        template_id, copy_id = run_smoke(api_base)
        first_run = snapshot_workflows(api_base)
        source_original = json.loads(
            json.dumps(first_run[SOURCE_WORKFLOW_ID], ensure_ascii=False)
        )
        template_original = get_template(api_base, template_id)

        stop_backend(process)
        process = None
        process = start_backend(api_port, db_path, log_paths[1])
        wait_for_health(f"{api_base}/health", process, log_paths[1])
        verify_after_restart(
            api_base, template_id, copy_id, source_original, template_original
        )
        success = True
        print(
            f"通过：模板 {template_id} 与副本 {copy_id} 独立保存，"
            "且来源、模板和编辑后的副本均在重启后持久化。"
        )
        return 0
    except Exception as exc:
        details = ""
        for log_path in log_paths:
            if log_path.exists():
                content = log_path.read_text(errors="replace").strip()
                if content:
                    details += f"\n{log_path.name}:\n{content[-4000:]}"
        print(f"workflow template launch smoke 失败：{exc}{details}", file=sys.stderr)
        return 1
    finally:
        stop_backend(process)
        if args.clean:
            shutil.rmtree(artifact_dir, ignore_errors=True)
        elif not success:
            print(f"失败现场已保留：{artifact_dir}", file=sys.stderr)
        else:
            print(f"日志与临时数据库：{artifact_dir}")


if __name__ == "__main__":
    raise SystemExit(main())
