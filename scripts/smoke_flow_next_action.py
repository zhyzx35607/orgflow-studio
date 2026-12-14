"""通过真实 FastAPI 服务验证工单的实际待办人、下一步流转与重启持久化。"""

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


def api_request(base_url: str, path: str, method: str = "GET", payload: dict[str, Any] | None = None) -> ApiResponse:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = Request(f"{base_url}{path}", data=body, headers=headers, method=method)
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


def expect_status(response: ApiResponse, expected: int, context: str) -> Any:
    if response.status != expected:
        raise SmokeFailure(f"{context}应返回 HTTP {expected}，实际 {response.status}：{response.body!r}")
    return response.body


def snapshot_ticket(base_url: str, ticket_id: str) -> dict[str, Any]:
    snapshot = expect_status(
        api_request(base_url, f"/workspaces/{WORKSPACE_ID}/snapshot"), 200, "读取工作区快照"
    )
    ticket = next((item for item in snapshot.get("tickets", []) if item.get("id") == ticket_id), None)
    if ticket is None:
        raise SmokeFailure(f"工作区快照中找不到工单 {ticket_id}")
    return ticket


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def run_flow(base_url: str) -> str:
    snapshot = expect_status(api_request(base_url, f"/workspaces/{WORKSPACE_ID}/snapshot"), 200, "读取流程配置")
    members = {member["id"]: member for member in snapshot["members"]}
    workflows = {workflow["id"]: workflow for workflow in snapshot["workflows"]}
    require("wf_capex_approval" in workflows, "工作区缺少 CAPEX 审批流程")
    require("mem_xu" in members, "工作区缺少 smoke 申请人 mem_xu")
    workflow = workflows["wf_capex_approval"]
    nodes = {node["id"]: node for node in workflow["nodes"]}

    submit = expect_status(
        api_request(
            base_url,
            f"/workspaces/{WORKSPACE_ID}/tickets",
            method="POST",
            payload={
                "formSchemaId": "schema_capex_procure",
                "workflowId": workflow["id"],
                "applicantId": "mem_xu",
                "title": f"Next action smoke {int(time.time())}",
                "values": {
                    "projectTitle": "Next action smoke procurement",
                    "procurementMode": "bidding",
                    "items": [{"itemName": "Smoke test device", "qty": 1, "unitPrice": 5000}],
                    "discountAmount": 0,
                    "taxRate": 0,
                },
            },
        ),
        201,
        "创建并提交低金额采购工单",
    )
    ticket_id = submit["id"]
    require(submit["status"] == "in_review", "新工单没有进入审批中状态")
    current_node_id = submit["currentNodeId"]
    current_assignees = submit.get("currentAssignees", [])
    require(current_node_id in nodes, f"工单当前节点 {current_node_id!r} 不在流程定义中")
    require(nodes[current_node_id]["kind"] == "serial_approval", "新工单没有停靠在首个审批节点")
    require(current_assignees, "首个审批节点没有实际待办人")
    require(all(member_id in members for member_id in current_assignees), "工单实际待办人不属于当前工作区")
    print(f"工单 {ticket_id} 当前节点 {current_node_id}，实际待办人：{', '.join(current_assignees)}")

    role_permissions = {role["id"]: set(role["permissions"]) for role in snapshot["roles"]}
    non_assignees = [
        member_id
        for member_id, member in members.items()
        if member_id not in current_assignees
        and any("ticket:approve" in role_permissions.get(role_id, set()) for role_id in member["roleIds"])
    ]
    require(non_assignees, "找不到具备审批权限但不是当前待办人的成员，无法验证负责人限制")
    non_assignee = non_assignees[0]
    rejected_action = api_request(
        base_url,
        f"/workspaces/{WORKSPACE_ID}/tickets/{ticket_id}/actions",
        method="POST",
        payload={"actorId": non_assignee, "action": "approve", "comment": "应被拒绝"},
    )
    require(rejected_action.status == 400, f"非当前待办负责人操作应返回 HTTP 400，实际 {rejected_action.status}")
    detail = rejected_action.body.get("detail", "") if isinstance(rejected_action.body, dict) else ""
    require("not an active assignee" in detail, f"拒绝原因没有指出当前待办负责人限制：{detail!r}")
    unchanged = snapshot_ticket(base_url, ticket_id)
    require(unchanged["currentAssignees"] == current_assignees, "拒绝非负责人操作后待办人发生变化")
    require(len(unchanged["auditLogs"]) == 1, "拒绝非负责人操作错误地写入了审批审计")

    first_approval_node = nodes[current_node_id]
    next_node_id = first_approval_node.get("nextNodeId")
    require(next_node_id in nodes, "首个审批节点未配置有效的下一节点")
    lead_actor = current_assignees[0]
    ticket = expect_status(
        api_request(
            base_url,
            f"/workspaces/{WORKSPACE_ID}/tickets/{ticket_id}/actions",
            method="POST",
            payload={"actorId": lead_actor, "action": "approve", "comment": "Smoke 初审同意"},
        ),
        200,
        "由实际待办负责人完成初审",
    )
    require(ticket["currentNodeId"] == next_node_id, "初审后工单没有进入流程配置中的下一节点")
    require(ticket["status"] == "in_review", "初审后工单未保持审批中状态")
    require(set(ticket.get("currentAssignees", [])) == {"mem_lin", "mem_chen"}, "初审后实际会签待办人与预期不符")

    countersign_actors: list[str] = []
    while ticket["currentNodeId"] == next_node_id:
        assignees = ticket.get("currentAssignees", [])
        require(assignees, "会签节点仍未完成但没有剩余实际待办人")
        actor_id = assignees[0]
        countersign_actors.append(actor_id)
        ticket = expect_status(
            api_request(
                base_url,
                f"/workspaces/{WORKSPACE_ID}/tickets/{ticket_id}/actions",
                method="POST",
                payload={"actorId": actor_id, "action": "approve", "comment": "Smoke 会签同意"},
            ),
            200,
            f"会签人 {actor_id} 完成审批",
        )
        if ticket["currentNodeId"] == next_node_id and ticket.get("currentAssignees"):
            require(actor_id not in ticket["currentAssignees"], "已完成会签的人员仍被列为当前待办人")

    require(set(countersign_actors) == {"mem_lin", "mem_chen"}, "会签没有由林知夏和陈予安各完成一次")
    end_node = next((node for node in workflow["nodes"] if node["kind"] == "end"), None)
    require(end_node is not None, "工作流没有结束节点")
    require(ticket["currentNodeId"] == end_node["id"], "低金额工单没有按网关路由到归档节点")
    require(ticket["status"] == "approved", "完成会签后工单没有归档批准")
    require(ticket.get("currentAssignees") == [], "已归档工单仍保留待办负责人")

    audits_path = f"/workspaces/{WORKSPACE_ID}/tickets/{ticket_id}/audits"
    audits = expect_status(api_request(base_url, audits_path), 200, "读取工单审计记录")
    require([audit["action"] for audit in audits] == ["submit", "approve", "approve", "approve"], "工单审计动作顺序不符")
    require(
        [audit["actorId"] for audit in audits[1:]] == [lead_actor, *countersign_actors],
        "审批审计中的实际处理人与请求不符",
    )
    require(all(audit["ticketId"] == ticket_id for audit in audits), "工单审计中包含其他工单记录")
    return ticket_id


def verify_after_restart(base_url: str, ticket_id: str) -> None:
    ticket = snapshot_ticket(base_url, ticket_id)
    require(ticket["status"] == "approved", "后端重启后工单终态没有持久化")
    require(ticket.get("currentAssignees") == [], "后端重启后已归档工单仍有待办人")
    audits = expect_status(
        api_request(base_url, f"/workspaces/{WORKSPACE_ID}/tickets/{ticket_id}/audits"), 200, "重启后读取工单审计记录"
    )
    require([audit["action"] for audit in audits] == ["submit", "approve", "approve", "approve"], "后端重启后审计记录没有完整持久化")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="启动隔离的 FastAPI 后端并验证审批工单的实际下一步流转。")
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
    artifact_dir = Path(tempfile.mkdtemp(prefix="flow-next-action-", dir=temp_root))
    db_path = artifact_dir / "orgflow.sqlite3"
    api_port = free_port()
    api_base = f"http://127.0.0.1:{api_port}/api"
    process: subprocess.Popen[bytes] | None = None
    log_paths = [artifact_dir / "backend-first-run.log", artifact_dir / "backend-after-restart.log"]
    success = False
    try:
        process = start_backend(api_port, db_path, log_paths[0])
        wait_for_health(f"{api_base}/health", process, log_paths[0])
        ticket_id = run_flow(api_base)

        stop_backend(process)
        process = None
        process = start_backend(api_port, db_path, log_paths[1])
        wait_for_health(f"{api_base}/health", process, log_paths[1])
        verify_after_restart(api_base, ticket_id)
        success = True
        print(f"通过：工单 {ticket_id} 完成审批归档，且后端重启后工单与审计仍持久化。")
        return 0
    except Exception as exc:
        details = ""
        for log_path in log_paths:
            if log_path.exists():
                content = log_path.read_text(errors="replace").strip()
                if content:
                    details += f"\n{log_path.name}:\n{content[-4000:]}"
        print(f"flow next action smoke 失败：{exc}{details}", file=sys.stderr)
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
