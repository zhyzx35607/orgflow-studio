"""通过真实 FastAPI、Vite 和已有 Chromium 验证交接文档下载及只读性。"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "examples/workflow_handoff/workflow.json"
WORKSPACE_ID = "ws_nebula"
SNAPSHOT_PATH = f"/api/workspaces/{WORKSPACE_ID}/snapshot"
WORKFLOWS_PATH = f"/api/workspaces/{WORKSPACE_ID}/workflows"
TICKETS_PATH = f"/api/workspaces/{WORKSPACE_ID}/tickets"
TICKET_TITLE = "合成交接文档验证工单（历史版本）"
LATEST_NAME = "合成新版流程（历史工单不得导出此标题）"
LATEST_DESCRIPTION = "仅供区分最新版与工单提交时快照，不得混入历史交接文档。"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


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
        except HTTPError as exc:
            if exc.code >= 500:
                raise RuntimeError(f"服务启动时返回 HTTP {exc.code}。") from exc
            time.sleep(0.2)
        except (OSError, URLError):
            time.sleep(0.2)
    raise RuntimeError(f"服务未能及时启动；私有诊断：\n{log_path.read_text(errors='replace')[-6000:]}")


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
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        url,
        data=body,
        method=method,
        headers={"Content-Type": "application/json", "X-Actor-ID": "mem_lin"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            return json.loads(response.read())
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"准备或读取合成数据失败：{method} HTTP {exc.code}，{detail}") from exc


def find_workflow(snapshot: dict[str, Any], workflow_id: str) -> dict[str, Any]:
    matches = [item for item in snapshot["workflows"] if item["id"] == workflow_id]
    require(len(matches) == 1, "API 快照中没有唯一的示例工作流。")
    return matches[0]


def prepare_fixture(api_url: str, source: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    initial = request_json(f"{api_url}{SNAPSHOT_PATH}")
    require(source["workspaceId"] == WORKSPACE_ID, "示例没有使用预期的种子工作空间。")
    require(
        any(item["id"] == source["formSchemaId"] for item in initial["schemas"]),
        "示例引用的表单不存在。",
    )
    known_members = {member["id"] for member in initial["members"]}
    require(
        all(
            member_id in known_members
            for node in source["nodes"]
            for member_id in node.get("assigneeIds", [])
        ),
        "示例引用了种子工作空间以外的负责人。",
    )
    saved = request_json(f"{api_url}{WORKFLOWS_PATH}", "POST", source)
    require(saved == source, "API 保存的示例与原始 WorkflowDefinition 不一致。")
    loaded = request_json(f"{api_url}{SNAPSHOT_PATH}")
    require(find_workflow(loaded, source["id"]) == source, "真实 API 未完整读回示例。")
    seed_ticket = next(
        (ticket for ticket in loaded["tickets"] if ticket["formSchemaId"] == source["formSchemaId"]),
        None,
    )
    require(seed_ticket is not None, "没有可复用合法表单值的种子工单。")
    ticket = request_json(
        f"{api_url}{TICKETS_PATH}",
        "POST",
        {
            "formSchemaId": source["formSchemaId"],
            "workflowId": source["id"],
            "applicantId": seed_ticket["applicantId"],
            "title": TICKET_TITLE,
            "values": seed_ticket["values"],
            "nowIso": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        },
    )
    require(ticket.get("workflowSnapshot") == source, "真实工单未保留提交时的流程快照。")
    newer = {**source, "name": LATEST_NAME, "description": LATEST_DESCRIPTION}
    latest = request_json(f"{api_url}{WORKFLOWS_PATH}", "POST", newer)
    require(latest["version"] == source["version"] + 1, "准备历史工单时未产生新的流程版本。")
    before = request_json(f"{api_url}{SNAPSHOT_PATH}")
    require(find_workflow(before, source["id"]) == latest, "API 未读回新版流程。")
    loaded_ticket = next(item for item in before["tickets"] if item["id"] == ticket["id"])
    require(loaded_ticket["workflowSnapshot"] == source, "更新定义时历史工单快照发生变化。")
    return before, loaded_ticket


def decode_mermaid(text: str) -> str:
    return re.sub(r"#(\d+);", lambda match: chr(int(match.group(1))), text)


def verify_markdown(markdown: str, workflow: dict[str, Any]) -> dict[str, int]:
    readable = html.unescape(markdown)
    require(bool(readable.splitlines()), "下载的 Markdown 为空。")
    require(workflow["name"] in readable.splitlines()[0], "下载的 Markdown 缺少中文流程标题。")
    require("交接" in readable.splitlines()[0], "下载的 Markdown 标题不是交接文档。")
    require(LATEST_NAME not in markdown, "历史工单错误地导出了最新流程标题。")
    require(LATEST_DESCRIPTION not in markdown, "历史交接文档混入了最新流程说明。")
    unfilled_assignee_nodes = 0
    for node in workflow["nodes"]:
        require(node["id"] in readable, f"文档遗漏原始节点 ID：{node['id']}。")
        require(node["name"] in readable, f"文档遗漏节点名称：{node['id']}。")
        if not node.get("assigneeIds"):
            heading = f"### {node['name']}\n"
            start = readable.find(heading)
            require(start >= 0, f"文档遗漏负责人为空的节点章节：{node['id']}。")
            section_end = re.search(r"^###? ", readable[start + len(heading) :], re.MULTILINE)
            section = readable[start:] if section_end is None else readable[start : start + len(heading) + section_end.start()]
            require(
                re.search(r"^\| 负责人（assigneeIds） \| 未填写 \|$", section, re.MULTILINE) is not None,
                f"文档没有如实标记负责人未填写：{node['id']}。",
            )
            unfilled_assignee_nodes += 1
        for branch in node.get("branches", []):
            require(branch["expression"] in readable, "文档没有原样保留分支表达式。")
    require(unfilled_assignee_nodes > 0, "示例未覆盖负责人未填写节点，不能验证该导出行为。")
    blocks = re.findall(r"^```mermaid\s*\n(.*?)^```\s*$", markdown, re.MULTILINE | re.DOTALL)
    require(len(blocks) == 1, "交接文档必须包含一个 Mermaid 流程图。")
    counts = verify_mermaid(blocks[0], workflow)
    require(counts["branch_edges"] > 0, "示例未覆盖条件分支边，不能验证分支导出。")
    require(counts["return_edges"] > 0, "示例未覆盖显式退回回路，不能验证回路导出。")
    counts["unfilled_assignee_nodes"] = unfilled_assignee_nodes
    return counts


def verify_mermaid(diagram: str, workflow: dict[str, Any]) -> dict[str, int]:
    lines = [line.strip() for line in diagram.splitlines() if line.strip()]
    require(bool(lines) and lines[0] == "flowchart TD", "Mermaid 没有声明预期的流程图方向。")
    declaration = re.compile(
        r'(?P<alias>[A-Za-z_][A-Za-z0-9_]*)\s*'
        r'(?:\(\["(?P<terminal>[^"]*)"\]\)|\["(?P<regular>[^"]*)"\]|\{"(?P<gateway>[^"]*)"\})'
    )
    edge = re.compile(
        r'(?P<source>[A-Za-z_][A-Za-z0-9_]*)\s+'
        r'(?P<arrow>-->|-\.->)(?:\|"(?P<label>[^"]*)"\|)?\s+'
        r'(?P<target>[A-Za-z_][A-Za-z0-9_]*)'
    )
    aliases: dict[str, str] = {}
    actual_nodes: Counter[tuple[str, str, str]] = Counter()
    parsed_edges: list[tuple[str, str, str, str]] = []
    for line in lines[1:]:
        node_match = declaration.fullmatch(line)
        if node_match is not None:
            alias = node_match["alias"]
            require(alias not in aliases, "Mermaid 重复声明节点别名。")
            shape = next(name for name in ("terminal", "regular", "gateway") if node_match[name] is not None)
            parts = node_match[shape].rsplit("<br/>ID：", 1)
            require(len(parts) == 2, "Mermaid 节点没有包含原始 ID。")
            name, node_id = (decode_mermaid(part) for part in parts)
            aliases[alias] = node_id
            actual_nodes[(node_id, name, shape)] += 1
            continue
        edge_match = edge.fullmatch(line)
        require(edge_match is not None, "Mermaid 存在未识别的声明或连线。")
        parsed_edges.append(
            (
                edge_match["source"],
                edge_match["target"],
                edge_match["arrow"],
                decode_mermaid(edge_match["label"] or ""),
            )
        )
    expected_nodes: Counter[tuple[str, str, str]] = Counter()
    expected_edges: Counter[tuple[str, str, str, str]] = Counter()
    counts = {"nodes": len(workflow["nodes"]), "forward_edges": 0, "branch_edges": 0, "default_edges": 0, "return_edges": 0}
    for node in workflow["nodes"]:
        kind = node["kind"]
        shape = "gateway" if kind == "condition_gateway" else "terminal" if kind in {"start", "end"} else "regular"
        expected_nodes[(node["id"], node["name"], shape)] += 1
        if kind == "condition_gateway":
            for branch in node.get("branches", []):
                label = (
                    f"分支：{branch['label']}；条件：{branch['expression']}；"
                    f"优先级：{branch['priority']}；ID：{branch['id']}"
                )
                expected_edges[(node["id"], branch["targetNodeId"], "-->", label)] += 1
                counts["branch_edges"] += 1
            if node.get("defaultNextNodeId"):
                expected_edges[(node["id"], node["defaultNextNodeId"], "-->", "默认分支")] += 1
                counts["default_edges"] += 1
        elif kind != "end" and node.get("nextNodeId"):
            expected_edges[(node["id"], node["nextNodeId"], "-->", "")] += 1
            counts["forward_edges"] += 1
        for target_id in node.get("allowReturnToNodeIds", []):
            expected_edges[(node["id"], target_id, "-.->", "允许退回（配置）")] += 1
            counts["return_edges"] += 1
    require(actual_nodes == expected_nodes, "Mermaid 节点、名称、原始 ID 或节点形状与源配置不一致。")
    actual_edges: Counter[tuple[str, str, str, str]] = Counter()
    for source_alias, target_alias, arrow, label in parsed_edges:
        require(source_alias in aliases and target_alias in aliases, "Mermaid 连线引用了未声明的节点。")
        actual_edges[(aliases[source_alias], aliases[target_alias], arrow, label)] += 1
    require(actual_edges == expected_edges, "Mermaid 全部前向、条件、默认或退回边与源配置不一致。")
    counts["total_edges"] = sum(actual_edges.values())
    return counts


async def run_browser_flow(
    frontend_url: str,
    browser_executable: Path | None,
    workflow: dict[str, Any],
    ticket: dict[str, Any],
    run_dir: Path,
) -> dict[str, Any]:
    try:
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请先安装 Playwright Python 包；本脚本不会下载浏览器。") from exc

    errors: dict[str, list[str]] = {
        "console_error": [],
        "pageerror": [],
        "http_5xx": [],
        "write_requests": [],
    }
    browser_cache = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright"))
    ).expanduser()
    expect.set_options(timeout=30_000)
    async with async_playwright() as playwright:
        explicit = browser_executable or (
            Path(os.environ["PLAYWRIGHT_EXECUTABLE_PATH"])
            if os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH")
            else None
        )
        executable = explicit or Path(playwright.chromium.executable_path)
        if explicit is None:
            candidates = sorted(
                browser_cache.glob("chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"),
                reverse=True,
            )
            candidates += sorted(browser_cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            executable = next((candidate for candidate in candidates if candidate.is_file()), executable)
        require(executable.is_file(), "找不到已有 Chromium；请通过 --browser-executable 指定，脚本不下载浏览器。")
        print("已找到现有 Chromium；只读复用，不下载浏览器。")
        browser = await playwright.chromium.launch(
            executable_path=str(executable), headless=True, args=["--no-sandbox"]
        )
        context = None
        try:
            context = await browser.new_context(
                accept_downloads=True, timezone_id="UTC", viewport={"width": 1440, "height": 1100}
            )
            context.on(
                "response",
                lambda response: errors["http_5xx"].append(f"HTTP {response.status}: {response.url}")
                if response.status >= 500
                else None,
            )
            context.on(
                "request",
                lambda request: errors["write_requests"].append(f"{request.method}: {request.url}")
                if request.method not in {"GET", "HEAD", "OPTIONS"}
                else None,
            )

            def capture_page(page: Any) -> None:
                page.on("pageerror", lambda error: errors["pageerror"].append(str(error)))
                page.on(
                    "console",
                    lambda message: errors["console_error"].append(message.text)
                    if message.type == "error"
                    else None,
                )

            context.on("page", capture_page)
            page = await context.new_page()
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
            print("正式入口：已进入“多级会签与工单流转”工作区。")
            card = page.locator(".ticket-card").filter(has_text=ticket["title"])
            await expect(card).to_have_count(1)
            await card.click()
            topology = page.locator(".dag-panel")
            await expect(topology.locator("h3")).to_contain_text(workflow["name"])
            await expect(topology.locator("h3")).to_contain_text(f"v{workflow['version']}")
            await expect(topology.locator("h3")).not_to_contain_text(LATEST_NAME)
            print("正式入口：已选中合成历史工单；拓扑匹配提交时版本，未显示新版标题。")
            await page.wait_for_load_state("networkidle")
            async with page.expect_download() as download_info:
                await topology.get_by_role("button", name="导出交接文档", exact=True).click()
            download = await download_info.value
            require(download.suggested_filename.endswith(".md"), "真实下载不是 Markdown 文件。")
            require(workflow["name"] in download.suggested_filename, "下载文件名没有使用当前可见流程名称。")
            download_path = run_dir / "workflow-handoff.md"
            await download.save_as(str(download_path))
            require(await download.failure() is None, "真实浏览器下载失败。")
            counts = verify_markdown(download_path.read_text(encoding="utf-8"), workflow)
            print("正式入口：已点击拓扑面板“导出交接文档”，并验证真实 Markdown 下载。")
            await topology.screenshot(path=str(run_dir / "workflow-topology.png"), animations="disabled")
            await page.wait_for_load_state("networkidle")
            await page.wait_for_timeout(300)
        finally:
            try:
                if context is not None:
                    await context.close()
            finally:
                await browser.close()
        if any(errors.values()):
            details = "\n".join(f"{kind}: {detail}" for kind, entries in errors.items() for detail in entries)
            raise RuntimeError(f"浏览器错误或导出写请求不能忽略：\n{details}")
    return {"graph": counts, "browser": {name: len(entries) for name, entries in errors.items()}}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="在隔离的临时 FastAPI/SQLite/Vite 中点击真实导出按钮，验证 Markdown、Mermaid 和只读性；不下载浏览器。"
    )
    parser.add_argument("--output-dir", type=Path, help="保留真实 Markdown、局部截图及脱敏报告的空目录；默认在 TMPDIR 下")
    parser.add_argument("--browser-executable", type=Path, help="复用现有 Chromium 可执行文件；默认只读查找已有 Playwright 缓存")
    args = parser.parse_args()
    if not (ROOT / "node_modules/vite").is_dir():
        print("交接文档验证失败：请先执行 npm ci。", file=sys.stderr)
        return 1
    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).expanduser().resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    os.environ["TMPDIR"] = str(tmp_root)
    tempfile.tempdir = str(tmp_root)
    output_dir = args.output_dir or tmp_root / (
        f"workflow-handoff-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
    )
    output_dir = output_dir.expanduser().resolve()
    if output_dir.exists() and (not output_dir.is_dir() or any(output_dir.iterdir())):
        print("交接文档验证失败：输出目录必须为空，避免覆盖或混入现有材料。", file=sys.stderr)
        return 1
    processes: list[subprocess.Popen[bytes]] = []
    with tempfile.TemporaryDirectory(prefix="workflow-handoff-private-", dir=tmp_root) as temporary_dir:
        run_dir = Path(temporary_dir)
        try:
            source_bytes = FIXTURE_PATH.read_bytes()
            source = json.loads(source_bytes.decode("utf-8"))
            api_port = free_port()
            web_port = free_port()
            while web_port == api_port:
                web_port = free_port()
            api_url = f"http://127.0.0.1:{api_port}"
            frontend_url = f"http://127.0.0.1:{web_port}"
            env = {
                **os.environ,
                "TMPDIR": str(run_dir),
                "PYTHONDONTWRITEBYTECODE": "1",
                "NODE_COMPILE_CACHE": str(run_dir / "node-cache"),
                "ORGFLOW_DB_PATH": str(run_dir / "orgflow.sqlite3"),
                "ORGFLOW_API_TARGET": api_url,
            }
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), env.get("PYTHONPATH")]))
            commands = [
                (
                    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                    ROOT / "backend",
                    f"{api_url}/api/health",
                    "backend.log",
                ),
                (
                    ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                    ROOT,
                    frontend_url,
                    "vite.log",
                ),
            ]
            for command, cwd, health_url, log_name in commands:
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
                wait_for_server(health_url, process, log_path)
            print("临时服务就绪；通过真实 API 保存样例并准备历史工单快照。")
            before, ticket = prepare_fixture(api_url, source)
            before_workflow = find_workflow(before, source["id"])
            result = asyncio.run(
                run_browser_flow(frontend_url, args.browser_executable, source, ticket, run_dir)
            )
            after = request_json(f"{api_url}{SNAPSHOT_PATH}")
            require(FIXTURE_PATH.read_bytes() == source_bytes, "导出前后源 JSON 字节发生变化。")
            require(find_workflow(after, source["id"]) == before_workflow, "导出改变了 API 中的流程定义。")
            require(after == before, "导出改变了整个工作空间的 API 快照。")
            report = {
                "result": "PASS",
                "fixture": "仓库内合成采购流程示例；仅在临时数据库运行",
                "assertions": {
                    "real_api_fixture_roundtrip": True,
                    "real_ui_download": True,
                    "historical_ticket_snapshot_preferred": True,
                    "chinese_title_and_original_ids": True,
                    "exact_mermaid_nodes_and_edges": True,
                    "original_branch_expressions_and_edges": True,
                    "explicit_default_and_return_edges": True,
                    "unfilled_assignees_preserved": True,
                    "source_json_bytes_unchanged": True,
                    "api_workflow_unchanged": True,
                    "workspace_snapshot_unchanged": True,
                    "no_write_requests": True,
                    "existing_browser_only": True,
                },
                "counts": result,
                "ui_operation": {
                    "entry": "多级会签与工单流转",
                    "ticket": "合成交接文档验证工单（历史版本）",
                    "action": "流程编排拓扑中的“导出交接文档”按钮",
                    "download": "workflow-handoff.md",
                    "topology_screenshot": "workflow-topology.png",
                },
                "sha256": {
                    "fixture": hashlib.sha256(source_bytes).hexdigest(),
                    "markdown": hashlib.sha256((run_dir / "workflow-handoff.md").read_bytes()).hexdigest(),
                },
                "artifacts": ["workflow-handoff.md", "workflow-topology.png", "report.json"],
            }
            (run_dir / "report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            output_dir.mkdir(parents=True, exist_ok=True)
            for name in report["artifacts"]:
                shutil.copyfile(run_dir / name, output_dir / name)
            print("中文标题、节点 ID、全部 Mermaid 节点与边、历史工单快照及导出只读性均通过。")
            print(
                "条件分支={branch_edges}，默认边={default_edges}，显式退回边={return_edges}，"
                "负责人未填写节点={unfilled_assignee_nodes}。".format(**result["graph"])
            )
            print("源 JSON 字节、API 流程定义与完整工作空间快照保持不变。")
            print("console.error=0，pageerror=0，HTTP 5xx=0，写请求=0。")
            public_output = str(output_dir.relative_to(ROOT)) if output_dir.is_relative_to(ROOT) else "指定输出目录"
            print(f"白名单验证产物：{public_output}")
        finally:
            for process in reversed(processes):
                stop(process)
    print("交接文档 smoke 通过；浏览器、服务、临时数据库和私有日志已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
