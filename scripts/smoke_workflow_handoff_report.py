"""通过真实 FastAPI、Vite 和 Chromium 验证工单 Markdown 交接报告导出。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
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
WORKFLOW_ID = "wf_capex_approval"
WORKFLOW_NAME = "研发采购多级会签与大额财务路由流"
TICKET_ID = "tkt_seed_gpu_cluster"
TICKET_TITLE = "边缘推理集群 GPU 扩容采购"
SNAPSHOT_PATH = f"/api/workspaces/{WORKSPACE_ID}/snapshot"

STATUS_LABELS = {
    "draft": "草稿",
    "in_review": "审批流转中",
    "returned": "已退回待修改",
    "approved": "已批准归档",
    "rejected": "已驳回终止",
    "withdrawn": "已撤销",
}
ACTION_LABELS = {
    "submit": "提交",
    "approve": "通过",
    "reject": "驳回",
    "return_to_node": "退回节点",
    "delegate": "转交",
    "resubmit": "重新提交",
    "withdraw": "撤销",
    "add_approver": "加签",
    "cc": "抄送",
    "auto_skip": "自动跳过",
}
ACTION_RESULTS = {
    "submit": "已提交",
    "approve": "已提交通过意见",
    "reject": "已驳回",
    "return_to_node": "已退回",
    "delegate": "已转交",
    "resubmit": "已重新提交",
    "withdraw": "已撤销",
    "add_approver": "已加签",
    "cc": "已抄送",
    "auto_skip": "已自动跳过",
}
EVENT_HEADER = re.compile(
    r"^(\d+)\. \*\*(.+?)\*\*｜节点「(.*?)」｜步骤状态：(.*?)｜操作人：(.*?)｜动作：(.*?)$"
)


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


def request_json(url: str) -> dict[str, Any]:
    request = Request(url, method="GET")
    try:
        with urlopen(request, timeout=15) as response:
            payload = json.loads(response.read())
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GET {url} 失败：HTTP {exc.code}，{detail}") from exc
    if not isinstance(payload, dict):
        raise TypeError(f"GET {url} 未返回 JSON 对象。")
    return payload


def require_one(records: Any, record_id: str, label: str) -> dict[str, Any]:
    if not isinstance(records, list):
        raise TypeError(f"工作空间快照缺少{label}列表。")
    matches = [record for record in records if record.get("id") == record_id]
    if len(matches) != 1:
        raise RuntimeError(f"{label}中应恰有一个 {record_id}，实际为 {len(matches)}。")
    return matches[0]


def member_name(member_id: str, ticket: dict[str, Any], members: list[dict[str, Any]]) -> str:
    member = next(
        (
            candidate
            for candidate in members
            if candidate.get("id") == member_id
            and candidate.get("workspaceId") == ticket.get("workspaceId")
        ),
        None,
    )
    return member.get("name") or f"成员编号 {member_id}" if member else f"成员编号 {member_id}"


def report_workflow_name(ticket: dict[str, Any], workflow: dict[str, Any]) -> str:
    snapshot = ticket.get("workflowSnapshot")
    if isinstance(snapshot, dict) and snapshot.get("name"):
        return snapshot["name"]
    if (
        workflow.get("id") == ticket.get("workflowId")
        and workflow.get("workspaceId") == ticket.get("workspaceId")
        and workflow.get("name")
    ):
        return workflow["name"]
    return ticket.get("workflowId") or "未提供"


def verify_report(
    report_path: Path,
    suggested_filename: str,
    ticket: dict[str, Any],
    workflow: dict[str, Any],
    members: list[dict[str, Any]],
) -> None:
    expected_filename = f"workflow-handoff-{TICKET_ID}.md"
    if suggested_filename != expected_filename or report_path.suffix != ".md":
        raise RuntimeError(
            f"下载文件名不符：建议文件名 {suggested_filename!r}，落盘路径 {report_path.name!r}。"
        )
    try:
        text = report_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise RuntimeError("下载的 Markdown 不是有效 UTF-8。") from exc

    if not text.startswith("# 审批运行交接报告\n"):
        raise RuntimeError("下载内容缺少交接报告 Markdown 标题。")
    expected_status = STATUS_LABELS.get(ticket.get("status"))
    if expected_status is None:
        raise RuntimeError(f"快照中存在未知工单状态：{ticket.get('status')!r}。")
    expected_fields = (
        f"- **流程名称：** {report_workflow_name(ticket, workflow)}",
        f"- **工单/运行标识：** {ticket['id']}",
        f"- **工单状态：** {expected_status}",
    )
    for field in expected_fields:
        if field not in text:
            raise RuntimeError(f"Markdown 未按源快照呈现字段：{field}")

    lines = text.splitlines()
    workflow_snapshot = ticket.get("workflowSnapshot")
    ticket_workflow = workflow_snapshot if isinstance(workflow_snapshot, dict) else workflow
    if ticket.get("status") == "in_review":
        current_node_id = ticket.get("currentNodeId")
        nodes = ticket_workflow.get("nodes", [])
        current_node = next(
            (node for node in nodes if node.get("id") == current_node_id), None
        )
        node_name = (current_node or {}).get("name") or current_node_id or "未提供"
        assignees = ticket.get("currentAssignees", [])
        assignee_names = "、".join(member_name(item, ticket, members) for item in assignees)
        if not assignee_names:
            assignee_names = "未分配"
        if f"- **节点：** {node_name}" not in lines:
            raise RuntimeError(f"Markdown 未按源快照呈现当前待处理节点：{node_name}。")
        if f"- **负责人：** {assignee_names}" not in lines:
            raise RuntimeError(f"Markdown 未按源快照呈现实际待办负责人：{assignee_names}。")

    audit_logs = ticket.get("auditLogs")
    if not isinstance(audit_logs, list) or not audit_logs:
        raise RuntimeError("示例工单没有审计记录，无法验证交接报告的事件顺序。")
    if not any(event.get("comment") for event in audit_logs):
        raise RuntimeError("示例工单没有实际意见，无法验证报告的意见内容。")

    section_title = f"## 实际步骤与结果（按记录顺序，共 {len(audit_logs)} 条记录）"
    if section_title not in lines:
        raise RuntimeError(f"Markdown 未按源快照呈现审计记录数量：{len(audit_logs)}。")
    header_indexes = [index for index, line in enumerate(lines) if EVENT_HEADER.match(line)]
    if len(header_indexes) != len(audit_logs):
        raise RuntimeError(
            f"Markdown 中审计事件数量不符：源快照 {len(audit_logs)} 条，报告 {len(header_indexes)} 条。"
        )

    parsed_events: list[dict[str, str]] = []
    for position, line_index in enumerate(header_indexes):
        match = EVENT_HEADER.match(lines[line_index])
        if match is None:
            raise RuntimeError("无法解析 Markdown 审计事件标题。")
        event_lines = lines[line_index + 1 : header_indexes[position + 1] if position + 1 < len(header_indexes) else len(lines)]
        while event_lines and not event_lines[-1].strip():
            event_lines.pop()
        comment = ""
        if "   - 意见：" in event_lines:
            comment_index = event_lines.index("   - 意见：")
            comment_lines = event_lines[comment_index + 1 :]
            if any(not value.startswith("     ") for value in comment_lines):
                raise RuntimeError(f"第 {position + 1} 条审计意见的 Markdown 缩进格式异常。")
            comment = "\n".join(value[5:] for value in comment_lines)
        elif any(value.strip() for value in event_lines):
            raise RuntimeError(f"第 {position + 1} 条审计事件包含无法解析的 Markdown 内容。")
        parsed_events.append(
            {
                "index": match.group(1),
                "timestamp": match.group(2),
                "node": match.group(3),
                "result": match.group(4),
                "actor": match.group(5),
                "action": match.group(6),
                "comment": comment,
            }
        )

    for position, (parsed, event) in enumerate(zip(parsed_events, audit_logs), start=1):
        action = event.get("action", "")
        expected = {
            "index": str(position),
            "node": event.get("nodeName") or event.get("nodeId") or "未记录节点",
            "result": ACTION_RESULTS.get(action, ""),
            "actor": event.get("actorName") or member_name(event.get("actorId", ""), ticket, members),
            "action": ACTION_LABELS.get(action, action),
            "comment": event.get("comment", ""),
        }
        for key, expected_value in expected.items():
            if parsed[key] != expected_value:
                raise RuntimeError(
                    f"第 {position} 条审计记录的 {key} 与源快照不符："
                    f"报告 {parsed[key]!r}，源快照 {expected_value!r}。"
                )
        if not parsed["timestamp"]:
            raise RuntimeError(f"第 {position} 条审计记录缺少时间。")


async def run_browser_flow(
    frontend_url: str,
    browser_executable: Path | None,
    download_path: Path,
    screenshot_path: Path,
) -> str:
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
    screenshot_path.parent.mkdir(parents=True, exist_ok=True)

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

        browser = await playwright.chromium.launch(
            executable_path=str(executable), headless=True, args=["--no-sandbox"]
        )
        context = None
        page = None
        suggested_filename = ""
        try:
            context = await browser.new_context(
                accept_downloads=True,
                timezone_id="UTC",
                viewport={"width": 1440, "height": 1100},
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

            workspace_select = page.locator("label.ctx-select").filter(has_text="空间:").locator("select")
            if await workspace_select.input_value() != WORKSPACE_ID:
                async with page.expect_response(
                    lambda response: response.url.endswith(SNAPSHOT_PATH)
                    and response.request.method == "GET"
                    and response.status == 200
                ):
                    await workspace_select.select_option(WORKSPACE_ID)

            await page.get_by_role("button", name="多级会签与工单流转", exact=False).click()
            ticket_card = page.locator(".ticket-card").filter(has_text=TICKET_TITLE)
            await expect(ticket_card).to_have_count(1)
            await ticket_card.click()
            await expect(page.locator(".workflow-layout")).to_contain_text(TICKET_ID)
            export_button = page.get_by_role("button", name="导出交接记录", exact=True)
            await expect(export_button).to_be_visible()
            async with page.expect_download() as download_info:
                await export_button.click()
            download = await download_info.value
            suggested_filename = download.suggested_filename
            await download.save_as(str(download_path))
            await page.screenshot(path=str(screenshot_path), full_page=True)

            errors = console_errors + page_errors + http_errors
            if errors:
                raise RuntimeError("浏览器出现错误：\n" + "\n".join(errors))
        except Exception as exc:
            diagnostics = [str(exc)]
            if page is not None:
                diagnostics.append(f"页面 URL：{page.url}")
                try:
                    diagnostics.append(
                        f"页面内容：{(await page.locator('body').inner_text(timeout=5_000))[:6_000]}"
                    )
                except PlaywrightError as diagnostic_error:
                    diagnostics.append(f"无法读取页面内容：{diagnostic_error}")
                try:
                    await page.screenshot(path=str(screenshot_path), full_page=True)
                except PlaywrightError as screenshot_error:
                    diagnostics.append(f"无法保存页面截图：{screenshot_error}")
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

    print(f"复用现有 Chromium：{executable}")
    print("console.error=0，pageerror=0，HTTP 5xx=0。")
    return suggested_filename


def main() -> int:
    parser = argparse.ArgumentParser(
        description="启动真实应用并验证审批运行交接 Markdown 下载；复用现有浏览器，不安装浏览器。"
    )
    parser.add_argument(
        "--browser-executable", type=Path, help="复用现有 Chromium；默认自动查找 Playwright 缓存"
    )
    parser.add_argument(
        "--screenshot",
        type=Path,
        help="保存正式页面截图；默认保存到 TMPDIR/workflow-handoff-report.png",
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        help="在下载校验和源数据不变检查均通过后，原样保留 Markdown 文件",
    )
    args = parser.parse_args()
    if not (ROOT / "node_modules/vite").is_dir():
        print("请先运行 npm ci，再执行交接报告 smoke。", file=sys.stderr)
        return 1

    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    screenshot_path = (
        args.screenshot.expanduser().resolve()
        if args.screenshot
        else tmp_root / "workflow-handoff-report.png"
    )
    with tempfile.TemporaryDirectory(prefix="workflow-handoff-", dir=tmp_root) as temporary_dir:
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
            source_workflow = require_one(before_snapshot.get("workflows"), WORKFLOW_ID, "工作流")
            if source_workflow.get("name") != WORKFLOW_NAME:
                raise RuntimeError(f"示例流程名称不符：{source_workflow.get('name')!r}。")
            source_ticket = require_one(before_snapshot.get("tickets"), TICKET_ID, "工单")
            if source_ticket.get("workflowId") != WORKFLOW_ID:
                raise RuntimeError(f"示例工单未关联预期流程 {WORKFLOW_ID}。")
            if source_ticket.get("title") != TICKET_TITLE:
                raise RuntimeError(f"示例工单标题不符：{source_ticket.get('title')!r}。")
            if source_ticket.get("status") != "in_review":
                raise RuntimeError(f"示例工单状态应为 in_review，实际为 {source_ticket.get('status')!r}。")
            members = before_snapshot.get("members")
            if not isinstance(members, list):
                raise TypeError("工作空间快照缺少成员列表。")

            download_path = run_dir / "workflow-handoff-report.md"
            suggested_filename = asyncio.run(
                run_browser_flow(
                    f"http://127.0.0.1:{web_port}",
                    args.browser_executable,
                    download_path,
                    screenshot_path,
                )
            )
            verify_report(
                download_path,
                suggested_filename,
                source_ticket,
                source_workflow,
                members,
            )

            after_snapshot = request_json(f"{api_base_url}{SNAPSHOT_PATH}")
            after_ticket = require_one(after_snapshot.get("tickets"), TICKET_ID, "工单")
            if after_ticket != source_ticket:
                raise RuntimeError("导出前后示例工单源记录发生变化。")
            for key, label in (("tickets", "工单"), ("workflows", "工作流")):
                if after_snapshot.get(key) != before_snapshot.get(key):
                    raise RuntimeError(f"导出前后工作空间{label}记录发生变化。")
            if args.report_output:
                report_output = args.report_output.expanduser().resolve()
                report_output.parent.mkdir(parents=True, exist_ok=True)
                report_output.write_bytes(download_path.read_bytes())
                print(f"已原样保留核验通过的 Markdown：{report_output}")
            print(
                f"已通过正式 UI 下载并独立核验 {suggested_filename}："
                f"流程名称、运行标识、状态、{len(source_ticket['auditLogs'])} 条审计顺序/动作/意见均匹配。"
            )
            print("导出前后 FastAPI 工单与工作流记录完全一致。")
            print(f"页面截图：{screenshot_path}")
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            print(f"工作流交接报告 smoke 失败：{exc}", file=sys.stderr)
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
    print("工作流交接报告 smoke 通过；浏览器、临时数据库、日志和服务已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
