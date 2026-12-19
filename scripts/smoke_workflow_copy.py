"""通过真实 FastAPI、Vite 和 Chromium 验证工作流复制与独立保存。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
SOURCE_WORKFLOW_ID = "wf_capex_approval"
SOURCE_WORKFLOW_NAME = "研发采购多级会签与大额财务路由流"
TARGET_NODE_ID = "node_dept_lead"
TARGET_NODE_NAME = "部门主管初审"
EDITED_NODE_NAME = "部门主管初审（复制验证）"
SNAPSHOT_PATH = f"/api/workspaces/{WORKSPACE_ID}/snapshot"
WORKFLOWS_PATH = f"/api/workspaces/{WORKSPACE_ID}/workflows"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        try:
            with urlopen(url, timeout=1):
                return
        except (OSError, URLError):
            time.sleep(0.2)
    raise RuntimeError(f"服务启动失败：{url}\n{log_path.read_text(errors='replace')}")


def stop(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)


def request_json(url: str, method: str = "GET", payload: dict[str, Any] | None = None) -> Any:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"} if data is not None else {}
    request = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {url} 失败：HTTP {exc.code}，{detail}") from exc


def require_workflow(snapshot: dict[str, Any], workflow_id: str) -> dict[str, Any]:
    workflows = snapshot.get("workflows")
    if not isinstance(workflows, list):
        raise TypeError("工作空间快照缺少工作流列表。")
    matches = [workflow for workflow in workflows if workflow.get("id") == workflow_id]
    if len(matches) != 1:
        raise RuntimeError(f"工作流列表中应恰有一个 {workflow_id}，实际为 {len(matches)}。")
    return matches[0]


def remap_reference(reference: str, node_id_map: dict[str, str]) -> str:
    if reference not in node_id_map:
        raise RuntimeError(f"工作流引用了不存在的源节点：{reference}。")
    return node_id_map[reference]


def verify_saved_clone(
    before_snapshot: dict[str, Any], after_snapshot: dict[str, Any]
) -> dict[str, Any]:
    before_workflows = before_snapshot.get("workflows", [])
    after_workflows = after_snapshot.get("workflows", [])
    if not isinstance(before_workflows, list) or not isinstance(after_workflows, list):
        raise TypeError("工作空间快照缺少工作流列表。")

    source = require_workflow(before_snapshot, SOURCE_WORKFLOW_ID)
    source_after = require_workflow(after_snapshot, SOURCE_WORKFLOW_ID)
    if source_after != source:
        raise RuntimeError("保存副本时原始工作流发生了变化。")

    before_ids = {workflow.get("id") for workflow in before_workflows}
    after_ids = {workflow.get("id") for workflow in after_workflows}
    added_workflows = [workflow for workflow in after_workflows if workflow.get("id") not in before_ids]
    if len(after_workflows) != len(before_workflows) + 1 or len(added_workflows) != 1:
        raise RuntimeError(
            f"保存副本应只新增一个工作流：保存前 {len(before_workflows)} 个，"
            f"保存后 {len(after_workflows)} 个，新增 {len(added_workflows)} 个。"
        )
    if not before_ids.issubset(after_ids):
        raise RuntimeError("保存副本时现有工作流列表中的 ID 发生变化。")

    clone = added_workflows[0]
    if clone.get("id") == SOURCE_WORKFLOW_ID:
        raise RuntimeError("副本复用了原始工作流 ID。")
    if clone.get("workspaceId") != source.get("workspaceId"):
        raise RuntimeError("副本没有保存在原始工作空间。")
    if clone.get("formSchemaId") != source.get("formSchemaId"):
        raise RuntimeError("副本没有保留原始表单关联。")

    source_nodes = source.get("nodes", [])
    clone_nodes = clone.get("nodes", [])
    if len(source_nodes) != len(clone_nodes):
        raise RuntimeError("副本节点数量与原始工作流不一致。")
    source_node_ids = [node.get("id") for node in source_nodes]
    clone_node_ids = [node.get("id") for node in clone_nodes]
    if len(set(source_node_ids)) != len(source_node_ids):
        raise RuntimeError("原始工作流包含重复节点 ID，无法验证副本映射。")
    if len(set(clone_node_ids)) != len(clone_node_ids):
        raise RuntimeError("副本包含重复节点 ID。")
    if set(source_node_ids) & set(clone_node_ids):
        raise RuntimeError("副本复用了原始工作流的节点 ID。")

    node_id_map = dict(zip(source_node_ids, clone_node_ids))
    source_target = next((node for node in source_nodes if node.get("id") == TARGET_NODE_ID), None)
    if source_target is None:
        raise RuntimeError(f"原始工作流缺少目标节点 {TARGET_NODE_ID}。")

    source_branch_ids = [
        branch.get("id")
        for node in source_nodes
        for branch in node.get("branches", [])
    ]
    clone_branch_ids = [
        branch.get("id")
        for node in clone_nodes
        for branch in node.get("branches", [])
    ]
    if len(source_branch_ids) != len(clone_branch_ids):
        raise RuntimeError("副本分支数量与原始工作流不一致。")
    if len(set(source_branch_ids)) != len(source_branch_ids):
        raise RuntimeError("原始工作流包含重复分支 ID，无法验证副本映射。")
    if len(set(clone_branch_ids)) != len(clone_branch_ids):
        raise RuntimeError("副本包含重复分支 ID。")
    if set(source_branch_ids) & set(clone_branch_ids):
        raise RuntimeError("副本复用了原始工作流的分支 ID。")

    for source_node, clone_node in zip(source_nodes, clone_nodes):
        expected_node = dict(source_node)
        expected_node["id"] = node_id_map[source_node["id"]]
        if source_node["id"] == TARGET_NODE_ID:
            expected_node["name"] = EDITED_NODE_NAME
        for reference_key in ("nextNodeId", "defaultNextNodeId"):
            if reference_key in source_node:
                expected_node[reference_key] = remap_reference(source_node[reference_key], node_id_map)
        if "allowReturnToNodeIds" in source_node:
            expected_node["allowReturnToNodeIds"] = [
                remap_reference(reference, node_id_map)
                for reference in source_node["allowReturnToNodeIds"]
            ]

        source_branches = source_node.get("branches", [])
        clone_branches = clone_node.get("branches", [])
        if len(source_branches) != len(clone_branches):
            raise RuntimeError(f"节点 {source_node['id']} 的分支数量发生变化。")
        expected_branches = []
        for source_branch, clone_branch in zip(source_branches, clone_branches):
            expected_branch = dict(source_branch)
            expected_branch["id"] = clone_branch.get("id")
            expected_branch["targetNodeId"] = remap_reference(
                source_branch["targetNodeId"], node_id_map
            )
            if clone_branch != expected_branch:
                raise RuntimeError(f"副本分支 {source_branch.get('id')} 未正确映射到副本节点。")
            expected_branches.append(expected_branch)
        if "branches" in source_node:
            expected_node["branches"] = expected_branches
        if clone_node != expected_node:
            raise RuntimeError(f"副本节点 {source_node['id']} 的数据或引用映射不正确。")

    edited_node = next(
        (node for node in clone_nodes if node.get("id") == node_id_map[TARGET_NODE_ID]), None
    )
    if edited_node is None or edited_node.get("name") != EDITED_NODE_NAME:
        raise RuntimeError("编辑后的节点名称未保存在新工作流中。")
    return clone


async def run_browser_flow(
    frontend_url: str,
    browser_executable: Path | None,
    source_workflow: dict[str, Any],
    source_ticket: dict[str, Any] | None,
) -> None:
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请在 Python 环境安装 Playwright Python 包；本脚本不会下载浏览器。") from exc

    browser_cache = Path(
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright"))
    ).expanduser()
    console_errors: list[str] = []
    page_errors: list[str] = []
    http_errors: list[str] = []
    expect.set_options(timeout=30_000)

    async with async_playwright() as playwright:
        executable = browser_executable or Path(playwright.chromium.executable_path)
        if not executable.is_file() and browser_executable is None:
            candidates = sorted(browser_cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            candidates += sorted(
                browser_cache.glob(
                    "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"
                ),
                reverse=True,
            )
            if candidates:
                executable = candidates[0]
        if not executable.is_file():
            raise RuntimeError(
                f"找不到已安装的 Chromium；请复用 {browser_cache}，或通过 --browser-executable 指定现有浏览器。"
            )
        print(f"复用现有 Chromium：{executable}")
        browser = await playwright.chromium.launch(
            executable_path=str(executable), headless=True, args=["--no-sandbox"]
        )
        context = None
        page = None
        try:
            context = await browser.new_context(
                timezone_id="UTC", viewport={"width": 1440, "height": 1100}
            )
            context.on(
                "response",
                lambda response: http_errors.append(f"HTTP {response.status}: {response.url}")
                if response.status >= 500
                else None,
            )
            page = await context.new_page()
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.on(
                "console",
                lambda message: console_errors.append(
                    f"{message.text} ({message.location.get('url', '')})"
                )
                if message.type == "error"
                else None,
            )
            page.set_default_timeout(30_000)
            await page.goto(frontend_url, wait_until="domcontentloaded", timeout=90_000)
            await expect(page.locator(".app-shell")).to_be_visible()
            async with page.expect_response(
                lambda response: response.url.endswith(SNAPSHOT_PATH)
                and response.request.method == "GET"
                and response.status == 200
            ):
                await page.locator(".gateway-switch select").select_option("fastapi")

            await page.get_by_role("button", name="多级会签与工单流转", exact=False).click()
            if source_ticket is not None:
                ticket_card = page.locator(".ticket-card").filter(has_text=source_ticket["title"])
                await expect(ticket_card).to_have_count(1)
                await ticket_card.click()

            topology = page.locator(".dag-panel")
            await expect(topology.locator("h3")).to_contain_text(source_workflow["name"])
            await topology.get_by_role("button", name="复制为新流程", exact=True).click()

            designer = page.get_by_role("region", name="Workflow DAG designer")
            await expect(designer).to_be_visible()
            target_node = designer.locator(
                'svg[aria-label="流程节点连接图"] text'
            ).filter(has_text=TARGET_NODE_NAME)
            await expect(target_node).to_have_count(1)
            await target_node.click()
            node_name = designer.get_by_label("名称")
            await expect(node_name).to_have_value(TARGET_NODE_NAME)
            await node_name.fill(EDITED_NODE_NAME)

            save_button = page.get_by_role("button", name="保存为新流程", exact=True)
            async with page.expect_response(
                lambda response: response.url.endswith(WORKFLOWS_PATH)
                and response.request.method == "POST"
            ) as save_response_info:
                await save_button.click()
            save_response = await save_response_info.value
            if save_response.status != 200:
                raise RuntimeError(f"保存新工作流失败：HTTP {save_response.status}")
            await expect(designer).to_have_count(0)

            errors = console_errors + page_errors + http_errors
            if errors:
                raise RuntimeError("浏览器出现错误：\n" + "\n".join(errors))
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            diagnostics = [str(exc)]
            if page is not None:
                diagnostics.append(f"页面 URL：{page.url}")
                try:
                    diagnostics.append(
                        f"页面内容：{(await page.locator('body').inner_text(timeout=5_000))[:6_000]}"
                    )
                except PlaywrightError as diagnostic_error:
                    diagnostics.append(f"无法读取页面内容：{diagnostic_error}")
            diagnostics.append(
                f"console.error={len(console_errors)}，pageerror={len(page_errors)}，HTTP 5xx={len(http_errors)}"
            )
            diagnostics.extend(console_errors + page_errors + http_errors)
            raise RuntimeError("\n".join(diagnostics)) from exc
        finally:
            try:
                if context is not None:
                    await context.close()
            finally:
                await browser.close()
    print("console.error=0，pageerror=0，HTTP 5xx=0。")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="启动真实应用并验证工作流复制、编辑、独立保存；不安装浏览器。"
    )
    parser.add_argument(
        "--browser-executable", type=Path, help="复用现有 Chromium；默认自动查找 Playwright 缓存"
    )
    args = parser.parse_args()
    if not (ROOT / "node_modules/vite").is_dir():
        print("请先运行 npm ci，再执行工作流复制 smoke。", file=sys.stderr)
        return 1

    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="workflow-copy-", dir=tmp_root) as temporary_dir:
        run_dir = Path(temporary_dir)
        processes: list[subprocess.Popen[bytes]] = []
        try:
            api_port = free_port()
            web_port = free_port()
            while web_port == api_port:
                web_port = free_port()
            env = {
                **os.environ,
                "TMPDIR": str(run_dir),
                "PYTHONDONTWRITEBYTECODE": "1",
                "NODE_COMPILE_CACHE": str(run_dir / "node-cache"),
            }
            env["PYTHONPATH"] = os.pathsep.join(
                filter(None, [str(ROOT), env.get("PYTHONPATH")])
            )
            env["ORGFLOW_DB_PATH"] = str(run_dir / "orgflow.sqlite3")
            env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
            commands = [
                (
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
                    ROOT / "backend",
                    f"http://127.0.0.1:{api_port}/api/health",
                    "backend.log",
                ),
                (
                    [
                        "npm",
                        "run",
                        "dev",
                        "--",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(web_port),
                        "--strictPort",
                    ],
                    ROOT,
                    f"http://127.0.0.1:{web_port}",
                    "vite.log",
                ),
            ]
            for command, cwd, url, log_name in commands:
                log_path = run_dir / log_name
                with log_path.open("wb") as log_handle:
                    process = subprocess.Popen(
                        command,
                        cwd=cwd,
                        env=env,
                        stdout=log_handle,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )
                processes.append(process)
                wait_for_server(url, process, log_path)

            api_base_url = f"http://127.0.0.1:{api_port}"
            before_snapshot = request_json(f"{api_base_url}{SNAPSHOT_PATH}")
            source_workflow = require_workflow(before_snapshot, SOURCE_WORKFLOW_ID)
            if source_workflow.get("name") != SOURCE_WORKFLOW_NAME:
                raise RuntimeError(f"源工作流名称不符：{source_workflow.get('name')}")
            source_tickets = [
                ticket
                for ticket in before_snapshot.get("tickets", [])
                if ticket.get("workflowId") == SOURCE_WORKFLOW_ID
            ]
            source_ticket = source_tickets[0] if source_tickets else None
            if source_ticket is None and before_snapshot.get("workflows", [])[0].get("id") != SOURCE_WORKFLOW_ID:
                raise RuntimeError("没有关联源工作流的工单，且源工作流不是默认工作流，无法定位 UI 拓扑。")

            asyncio.run(
                run_browser_flow(
                    f"http://127.0.0.1:{web_port}",
                    args.browser_executable,
                    source_workflow,
                    source_ticket,
                )
            )
            after_snapshot = request_json(f"{api_base_url}{SNAPSHOT_PATH}")
            clone = verify_saved_clone(before_snapshot, after_snapshot)
            print(
                f"已在 FastAPI 工作流列表中找到新 ID {clone['id']}，"
                f"原始流程 {SOURCE_WORKFLOW_ID} 未变，副本节点和分支 ID 独立且引用映射正确。"
            )
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            print(f"工作流复制 smoke 失败：{exc}", file=sys.stderr)
            for log_name in ("backend.log", "vite.log"):
                log_path = run_dir / log_name
                if log_path.is_file():
                    print(
                        f"{log_name}：\n{log_path.read_text(errors='replace')[-6_000:]}",
                        file=sys.stderr,
                    )
            return 1
        finally:
            for process in reversed(processes):
                stop(process)
    print("工作流复制 smoke 通过；浏览器、临时数据库、日志和服务已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
